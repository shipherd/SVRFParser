"""DFM OR: property merging with a prefix target and optional output mode."""

from . import ast
from .measurement_fields import argument, head, keep_infix_line, no_extra_field
from .scalar_values import remember_fact, scoped_lookup

OP = "DFM OR"
_MERGE = {"SUM", "MINIMUM", "MAXIMUM", "AVERAGE", "REPRESENT", "VECTOR"}
_MODE = {"ONTO", "EDGE", "CLUSTER"}
_EDGE = {"CONFLICTS", "BOTH"}
FIELDS = _MERGE | _MODE | _EDGE | {"FULLMATCH", "STRICT"}


def _peek(p, choices):
    i = p._next_non_newline_index()
    if head(p, i, choices) and not keep_infix_line(p, i, OP):
        return p.tokens[i].value
    return None


def _option(p, key):
    i = p._next_non_newline_index()
    p.pos = i + 1
    args = []
    if key == "EDGE":
        while child := _peek(p, _EDGE):
            args.append(_option(p, child))
    return p._finish_node(ast.GeometryOption(key, args), i)


def parse(p, loc):
    fields = []
    if _peek(p, {"ONTO"}):
        fields.append(_option(p, "ONTO"))
    inputs = [argument(p, FIELDS, OP, "an input layer", layer=True, bp=35, keep_next=True)]
    while layer := argument(p, FIELDS, OP, "", layer=True, bp=35, optional=True, keep_next=True):
        inputs.append(layer)
    # Merge policy may also follow the output mode; only ONTO is positional.
    while key := _peek(p, FIELDS):
        if key == "ONTO":
            p._field_error("ONTO must precede the DFM OR inputs")
        if key in _EDGE:
            p._field_error(key + " requires EDGE")
        fields.append(_option(p, key))
    no_extra_field(p, OP)
    return ast.DRCOp(OP, inputs, [], fields, **loc)


def _source(v, scope, layer):
    """A property operation carries its primary geometry, even through aliases."""
    from .offgrid import layer_type

    if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
        return scoped_lookup(v.dfm_or_sources, scope, v.symbol_table.guards)(layer)
    if isinstance(layer, ast.DRCOp) and layer.op in {"DFM PROPERTY", "DFM PROPERTY MERGE"} and layer.operands:
        primary = layer.operands[0]
        if layer.op == "DFM PROPERTY MERGE":
            return layer, "polygon"
        source = _source(v, scope, primary)
        return layer, source[1] if source else layer_type(v, scope, primary)
    return None


def remember_source(v, scope, node):
    source = _source(v, scope, getattr(node, "expression", None))
    remember_fact(v.dfm_or_sources, node.name.upper(), source, scope, v.symbol_table.guards)


def _property_type(value):
    if isinstance(value, ast.NumberLiteral):
        return "number"
    if isinstance(value, ast.StringLiteral):
        return "string"
    if isinstance(value, ast.FuncCall):
        if value.name in {"VECTOR", "VNETID", "VSTRING"}:
            return value.name
        if value.name in {"NETID", "GLOBALNETID", "NONETID"}:
            return "netid"
        if value.name in {"EMPTYSTRING", "SPROPERTY", "PSPROPERTY"}:
            return "string"
        if value.name in {"AREA", "PERIMETER", "LENGTH", "COUNT", "PROPERTY"}:
            return "number"
    return None


def _signature(source):
    # PRESERVE and aggregate properties can add names not declared in these fields.
    properties = {}
    for field in source.modifiers:
        if isinstance(field, ast.GeometryOption):
            if field.kind in {"PRESERVE", "BY NET", "BY CELL", "ACCUMULATE"}:
                return None
            continue
        name = field.name.value
        if name == "-" or name.startswith("+"):
            continue
        if "$" in name or name in properties:
            return None
        properties[name] = _property_type(field.expression)
    return properties


def _mismatch(sources):
    known = None
    for source in sources:
        fields = _signature(source)
        if fields is None:
            continue
        if known is None:
            known = fields
        elif known.keys() != fields.keys():
            return True
        else:
            for name, kind in fields.items():
                if kind and known[name] and known[name] != kind:
                    return True
                if kind:
                    known[name] = kind
    return False


def result_kind(v, scope, op, *, report=False):
    """Check a merge and propagate only a valid output to later layer consumers."""
    from .offgrid import layer_type

    valid = True

    def issue(code, message, site):
        nonlocal valid
        valid = False
        if report:
            v.error("semantic.dfm_or." + code, message, site)

    flags = {f.kind for f in op.modifiers}
    seen = set()
    for f in op.modifiers:
        key = f.kind
        if key in seen:
            issue("duplicate", "Repeated DFM OR option", f)
        elif key in _MERGE and seen & _MERGE:
            issue("merge", "Choose one DFM OR merge method", f)
        elif key in _MODE and seen & _MODE:
            issue("mode", "Choose one of ONTO, EDGE or CLUSTER", f)
        elif key == "ONTO" and len(op.operands) < 2:
            issue("layers", "DFM OR ONTO requires at least two input layers", f)
        elif key == "FULLMATCH" and not flags & {"ONTO", "CLUSTER"}:
            issue("fullmatch", "FULLMATCH requires ONTO or CLUSTER", f)
        if key == "EDGE":
            for child in f.arguments[1:]:
                issue("edge", "Choose only one EDGE qualifier", child)
        seen.add(key)
    if not valid:
        return None

    result = "edge" if "EDGE" in flags else "error" if "CLUSTER" in flags else "polygon"
    sources = []
    for i, layer in enumerate(op.operands):
        source = _source(v, scope, layer)
        if source:
            sources.append(source[0])
            kind = source[1]
        else:
            kind = layer_type(v, scope, layer)
        if kind == "original":
            kind = "polygon"
        if kind == "invalid":
            issue("layer_kind", "Invalid original layer number", layer)
        elif "ONTO" in flags:
            if not i:
                result = kind
        elif kind is not None and result != "edge" and kind != result:
            message = ("CLUSTER requires derived error layers" if result == "error" else
                       "DFM OR requires polygon layers without ONTO, EDGE or CLUSTER")
            issue("layer_kind", message, layer)
    if valid and report and "STRICT" in flags and len(sources) > 1 and _mismatch(sources):
        strict = next(f for f in op.modifiers if f.kind == "STRICT")
        v.warning("semantic.dfm_or.strict", "DFM OR STRICT inputs have different properties", strict)
    return result if valid else None
