"""DFM PATTERN MEASURE target lists, seed regions and measurement clauses."""

from . import ast, measurement_fields as fields, measurement_formula
from .exceptions import ParseError
from .tokens import TokenType as T

OP = "DFM PATTERN MEASURE"
_ALIASES = {"MIN_INT": "INT_DIST", "MIN_EXT": "EXT_DIST", "MIN_ENC": "ENC_DIST",
            "MIN_C2C": "C2C_DIST", "MIN_CENTER_TO_CENTER": "CTR2CTR_DIST", "POLYGON_COUNT": "POLYGON_CNT"}
_SINGLE = {"AREA_PROP", "DENSITY_PROP", "POLYGON_CNT", "VERTEX_CNT"}
_DISTANCES = {"INT_DIST", "EXT_DIST", "ENC_DIST", "C2C_DIST", "CTR2CTR_DIST", "V2V_DIST", "DIST"}
_MEASURES = _SINGLE | _DISTANCES | _ALIASES.keys()
LAYER_FIELDS = _MEASURES | {"SEED", "BY_POLYGON"}
_COMMON = {"CLASSIFY_PROPERTY", "DUP_COUNT", "CLASS_SORT_KEY", "OUTPUT"}
_GLOBAL = _COMMON | {"STORE_PATTERNS", "MEASURE_HALO", "HALO_EXPRESSION", "COMPARE", "MIN_VALUE"}
# The shared lexer normalizes PROP to PROPERTY.
_LOCAL = {"MIN", "MAX", "NOT_INTERACT", "HALO", "PROPERTY", "KEEP_ORIGINAL", "INSIDE_ONLY", "THRESHOLD"}
_ORIGINS = {"FROM_EDGES", "FROM_EXTENTS"}
_QUADRANTS = {"Q1", "Q2", "Q3", "Q4"}
_REGIONS = {"QUADRANT", "RING", "CUSTOM"}
_AGGREGATES = {"MIN", "MAX", "AVG"}
_FIELDS = (LAYER_FIELDS | _GLOBAL | _LOCAL | _ORIGINS | _REGIONS | _AGGREGATES |
           {"UNMERGED", "ALLOWED_SHIFT", "EXPRESSION", "OUTPUT_PROP", "ASCENDING", "DESCENDING",
            "CONSISTENT", "NO_HIER", "ALL", "REP"})


def _peek(p, keys=_FIELDS):
    i = p._next_non_newline_index()
    return (p.tokens[i].value if fields.head(p, i, keys) else None), i


def _option(p, i, args=(), key=None):
    return p._finish_node(ast.GeometryOption(key or p.tokens[i].value, list(args)), i)


def _label(p, owner, *, in_call=False):
    key, i = _peek(p)
    t = p.tokens[i]
    # DUP_COUNT, in particular, is also a common name for the resulting property.
    if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
            or not in_call and (key and key != owner or i != p.pos and p._field_starts_statement(i))):
        p._field_error(owner + " requires a property name", i)
    p.pos = i
    return p._finish_node(ast.DfmPropertyLabel(p._parse_name(preserve_case=True)), i)


def _number(p, owner):
    return fields.argument(p, _FIELDS, owner, "a numeric value", numeric=True, keep_next=True)


def _layer(p, owner, label=None):
    key, i = _peek(p)
    t = p.tokens[i]
    # A name like MASK can start a statement. Claim it when followed by a
    # measurement field, but never take the name of a following definition.
    if (key == "SEED" and owner not in {OP, "BY_POLYGON"}
            or not key and t.type == T.IDENT and not p._field_definition(i)
            and p._field_starts_statement(i) and fields.head(p, p._next_non_newline_index(i+1), _FIELDS)):
        p.pos = i+1
        return p._finish_node(ast.LayerRef(t.raw.upper()), i)
    return fields.argument(p, _FIELDS, owner, label, layer=True, optional=label is None, keep_next=True)


def _dimensions(p, owner, *, ring=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    # In a dimension pair '::' separates scalar values, not a qualified name.
    if t.type == T.IDENT and p.tokens[p._next_non_newline_index(i+1)].raw == "::":
        p.pos = i+1
        first = p._finish_node(ast.LayerRef(t.value), i)
    else:
        first = _number(p, owner)
    j = p._next_non_newline_index()
    if p._take_field_token(T.SYMBOL, "::"):
        sep = p._finish_node(ast.OperationClause("::"), j)
        return [first, sep, _number(p, owner)]
    if ring:
        p._field_error("RING requires two halo values separated by ::", j)
    return [first]


def _region(p, key, i):
    p.pos = i+1
    if key == "RING":
        args = _dimensions(p, key, ring=True)
    elif key == "QUADRANT":
        args, seen = [], set()
        while True:
            q, j = _peek(p, _QUADRANTS)
            if not q:
                break
            if q in seen:
                p._field_error("Repeated quadrant", j)
            seen.add(q)
            p.pos = j+1
            args.append(_option(p, j))
        if not args:
            p._field_error("QUADRANT requires at least one quadrant")
    else:
        side, j = _peek(p, {"TOP", "BOTTOM", "LEFT", "RIGHT"})
        if not side:
            p._field_error("CUSTOM requires a direction", j)
        p.pos = j+1
        args = [_option(p, j), _number(p, key)]
        extend, j = _peek(p, {"EXTEND"})
        if extend and fields.head(p, p._next_non_newline_index(j+1), {"BY"}):
            p.pos = p._next_non_newline_index(j+1)+1
            args.append(_option(p, j, [_number(p, "EXTEND BY")], "EXTEND BY"))
    return _option(p, i, args)


def _halo(p, start, *, seed=False, unmerged=False, edges=False):
    key, i = _peek(p)
    if key in _REGIONS:
        if seed or unmerged and key != "RING" or edges and key == "RING":
            p._field_error("Incompatible pattern measurement region", i)
        return _option(p, start, [_region(p, key, i)])
    if key in _AGGREGATES:
        p.pos = i+1
        if not p._take_field_token(T.SYMBOL, "("):
            p._field_error(key + " requires (")
        prop = _label(p, key, in_call=True)
        if not p._take_field_token(T.SYMBOL, ")"):
            p._field_error(key + " requires )")
        args = [p._finish_node(ast.FuncCall(key, [prop]), i)]
    elif key == "EXPRESSION":
        p.pos = i+1
        args = [_option(p, i, [_label(p, key)])]
    else:
        args = _dimensions(p, p.tokens[start].value)
    origin, i = _peek(p, _ORIGINS)
    if origin:
        if origin == "FROM_EDGES" and len(args) > 1:
            p._field_error("FROM_EDGES requires a single halo dimension", i)
        p.pos = i+1
        args.append(_option(p, i))
    return _option(p, start, args)


def _formula(p):
    start = p._next_non_newline_index()
    if p.tokens[start].raw != "[":
        p._field_error("HALO_EXPRESSION requires a bracketed expression", start)
    formula = measurement_formula.brackets(p, start)
    # Aggregate arguments are literal property keys, not scalar or layer references.
    for node in formula.walk():
        if isinstance(node, ast.FuncCall):
            if (node.name not in _AGGREGATES or len(node.args) != 1
                    or not isinstance(node.args[0], (ast.LayerRef, ast.StringLiteral))):
                p._field_error("Expected a halo property aggregate", start)
            arg, = node.args
            name = arg.value if isinstance(arg, ast.StringLiteral) else arg.source_text or arg.name
            if not name:
                p._field_error("Expected a halo property name", start)
            node.args[0] = ast.DfmPropertyLabel(name, filename=arg.filename).set_span(
                arg.line, arg.col, arg.end_line, arg.end_col, arg.start_offset, arg.end_offset, arg.source_text)
        elif (isinstance(node, ast.BinaryOp) and node.op not in {"+", "-", "*", "/"}
              or isinstance(node, ast.UnaryOp) and node.op not in {"+", "-"}
              or isinstance(node, ast.StringLiteral)):
            p._field_error("Expected halo arithmetic", start)
    return formula


def _measurement(p, key, start, polygon, unmerged, edges, shift):
    op = _ALIASES.get(key, key)
    if polygon and op not in {"INT_DIST", "VERTEX_CNT", "AREA_PROP"}:
        p._field_error(key + " is not available with BY_POLYGON", start)
    args = [_layer(p, key, "a layer")]
    if not polygon and op in _DISTANCES:
        second = _layer(p, key, "a second layer" if op == "ENC_DIST" else None)
        if second is not None:
            args.append(second)
    seen = set()
    while True:
        k, i = _peek(p, _LOCAL)
        if not k:
            break
        if k in seen or k in {"MIN", "MAX"} and seen & {"MIN", "MAX"}:
            p._field_error("Repeated measurement option", i)
        if (polygon and k not in {"MIN", "MAX", "PROPERTY"}
                or k in {"MIN", "MAX"} and op in _SINGLE
                or k == "MAX" and (op not in {"INT_DIST", "V2V_DIST"} or "NOT_INTERACT" in seen)
                or k == "NOT_INTERACT" and (op != "V2V_DIST" or "MAX" in seen)
                or k == "KEEP_ORIGINAL" and not shift
                or k == "THRESHOLD" and op != "CTR2CTR_DIST"):
            p._field_error("Incompatible measurement option " + k, i)
        seen.add(k)
        p.pos = i+1
        if k == "HALO":
            args.append(_halo(p, i, unmerged=unmerged, edges=edges))
            continue
        values = []
        if k == "PROPERTY":
            args.append(_option(p, i, [_label(p, k)], "PROP"))
            continue
        elif k == "THRESHOLD":
            values = fields.bounds(p, _FIELDS, k, numeric=True, keep_next=True)
            if not values or len(values) > 2:
                p._field_error("THRESHOLD requires a constraint", i)
        args.append(_option(p, i, values))
    return _option(p, start, args)


def _global(p, key, start, unmerged, edges):
    args = []
    if key == "MEASURE_HALO":
        return _halo(p, start, unmerged=unmerged, edges=edges)
    if key == "OUTPUT":
        mode, i = _peek(p, {"ALL", "REP"})
        if not mode:
            p._field_error("OUTPUT requires ALL or REP", i)
        p.pos = i+1
        args.append(_option(p, i))
        if mode == "REP":
            for flag in ("CONSISTENT", "NO_HIER"):
                if p._take_field_token(T.IDENT, flag):
                    args.append(_option(p, p.pos-1))
    elif key in {"COMPARE", "MIN_VALUE"}:
        while True:
            word, i = _peek(p)
            if word:
                break
            args.append(_label(p, key))
        if word != "OUTPUT_PROP" or len(args) < 2:
            p._field_error(key + " requires at least two properties and OUTPUT_PROP", i)
        p.pos = i+1
        args.append(_option(p, i, [_label(p, word)]))
    elif key != "STORE_PATTERNS":
        args.append(_label(p, key))
        if key == "HALO_EXPRESSION":
            args.append(_formula(p))
        elif key == "CLASS_SORT_KEY":
            order, i = _peek(p, {"ASCENDING", "DESCENDING"})
            if order:
                p.pos = i+1
                args.append(_option(p, i))
    return _option(p, start, args)


def parse(p, loc):
    try:
        return _parse(p, loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise


def _parse(p, loc):
    key, i = _peek(p)
    polygon = key == "BY_POLYGON"
    modifiers = []
    unmerged = edges = shift = False
    if polygon:
        p.pos = i+1
        target = _layer(p, key, "a target layer")
        layers = [_option(p, i, [target])]
    else:
        layers = [_layer(p, OP, "a target layer")]
        while (layer := _layer(p, OP)) is not None:
            layers.append(layer)
        key, start = _peek(p)
        if key != "SEED":
            p._field_error(OP + " requires SEED", start)
        p.pos = start+1
        args = [_layer(p, key, "a layer")]
        if p._take_field_token(T.IDENT, "UNMERGED"):
            unmerged = True
            args.append(_option(p, p.pos-1))
        if not p._take_field_token(T.IDENT, "HALO"):
            p._field_error("SEED requires HALO")
        halo = _halo(p, p.pos-1, seed=True)
        edges = getattr(halo.arguments[-1], "kind", None) == "FROM_EDGES"
        args.append(halo)
        if p._take_field_token(T.IDENT, "ALLOWED_SHIFT"):
            if edges:
                p._field_error("ALLOWED_SHIFT cannot follow FROM_EDGES", p.pos-1)
            shift = True
            args.append(_option(p, p.pos-1, [_number(p, "ALLOWED_SHIFT")]))
        modifiers.append(_option(p, start, args))

    measured, seen = False, set()
    while True:
        key, i = _peek(p)
        if not key or fields.keep_infix_line(p, i, OP):
            break
        p.pos = i+1
        if key in _MEASURES:
            modifiers.append(_measurement(p, key, i, polygon, unmerged, edges, shift))
            measured = True
        elif key in (_COMMON if polygon else _GLOBAL) and key not in seen:
            if key not in {"HALO_EXPRESSION", "COMPARE", "MIN_VALUE"}:
                seen.add(key)
            modifiers.append(_global(p, key, i, unmerged, edges))
        else:
            p._field_error("Unexpected or repeated pattern measure option " + key, i)
    if not measured:
        p._field_error(OP + " requires a measurement", i)
    fields.no_extra_field(p, OP)
    return ast.DRCOp(OP, layers, [], modifiers, **loc)
