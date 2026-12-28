"""Ordinary OFFGRID: grid axes, polygon restriction and ordered displacements."""

from math import ulp

from . import ast, dfm_copy, dfm_or, dimensional_operands, polygon_merge_state
from .command_dictionary import DRAWN_CHECKS
from .edge_selection import MODES as EDGE_SELECTIONS
from .measurement_fields import argument, head, phrase
from .numeric_expression import FUNCTIONS, integral_operand
from .operation_schema import LENGTH_SELECTIONS, POLYGON_CONTRACTS
from .preprocessor_guards import coverage, guarded_fields
from .scalar_values import constant_number, numeric_layer_kind, remember_fact, scoped_lookup
from .tokens import TokenType as T

_MODES = {"RELATIVE", "ABSOLUTE"}
_SIDES = {"INSIDE", "OUTSIDE"}
_FIELDS = _MODES | _SIDES | {"CENTERS", "EDGE", "REGION", "OFFSET", "HINT"}


def _follow(p, i, words):
    return head(p, p._next_non_newline_index(i+1), words)


def _independent(p, i):
    if i == p.pos or not p._segmenter.starts_infix_line(i):
        return False
    j = p._next_non_newline_index(i+1)
    return not (head(p, j, {"INSIDE"}) and _follow(p, j, {"OF"}) or
                head(p, i, {"OFFSET"}) and head(p, j, _SIDES) and _follow(p, j, {"BY"}))


def _optional_number(p):
    if _independent(p, p._next_non_newline_index()):
        return None
    return argument(p, _FIELDS, "", "", numeric=True, optional=True)


def _offset(p):
    args = []
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "-":
        p._field_error("Negative OFFSET coordinates require parentheses", i)
    x = _optional_number(p)
    if x is not None:
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "-":
            p._field_error("Negative OFFSET coordinates require parentheses", j)
        args = [x, argument(p, _FIELDS, "OFFSET", "a y offset", numeric=True)]
    i = p._next_non_newline_index()
    if head(p, i, _SIDES) and _follow(p, i, {"BY"}):
        kind = p.tokens[i].value + " BY"
        p.pos = i+1
        phrase(p, ("BY",), "OFFSET")
        distance = argument(p, _FIELDS, kind, "a displacement", numeric=True)
        args.append(p._finish_node(ast.GeometryOption(kind, [distance]), i))
    if not args:
        p._field_error("OFFSET requires two coordinates or a directional displacement")
    return args


def parse(p, loc):
    layer = argument(p, _FIELDS, "OFFGRID", "an input layer", layer=True)
    axes = [layer, argument(p, _FIELDS, "OFFGRID", "a grid resolution", numeric=True)]
    y = _optional_number(p)
    if y is not None:
        axes.append(y)
    fields = []
    while head(p, i := p._next_non_newline_index(), _FIELDS) and not _independent(p, i):
        key = p.tokens[i].value
        if key in _SIDES and not (key == "INSIDE" and _follow(p, i, {"OF"})):
            if _follow(p, i, {"BY"}):
                p._field_error("Each directional displacement requires its own OFFSET", i)
            break  # Ordinary INSIDE or OUTSIDE belongs to the enclosing expression.
        p.pos = i+1
        args = []
        if key == "INSIDE":
            phrase(p, ("OF", "LAYER"), "INSIDE OF LAYER")
            key = "INSIDE OF LAYER"
            args.append(argument(p, _FIELDS, key, "a restriction layer", layer=True))
            j = p._next_non_newline_index()
            if head(p, j, _MODES) and not _independent(p, j):
                p.pos = j+1
                args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
        elif key in _MODES:
            p._field_error(key + " requires INSIDE OF LAYER", i)
        elif key == "OFFSET":
            args = _offset(p)
        elif key == "REGION":
            value = _optional_number(p)
            if value is not None:
                args.append(value)
        fields.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp("OFFGRID", axes, [], fields, **loc)


def check_tail(p):
    i = p.pos
    t = p.tokens[i]
    if (t.type in {T.NUMBER, T.STRING} or t.raw in {"(", "$"}) and not p._field_definition(i):
        p._field_error("Unexpected extra OFFGRID numeric field", i)


def output_kind(expr, guards, region, shared=()):
    if isinstance(expr, ast.DRCOp) and expr.op in LENGTH_SELECTIONS:
        return "edge"
    if isinstance(expr, ast.ConstrainedExpr):
        expr = expr.expr
    if isinstance(expr, ast.NumberLiteral) and type(expr.value) is int and 0 <= expr.value <= 1048575:
        return "polygon"
    op = getattr(expr, "op", None)
    if op in DRAWN_CHECKS:
        return "error"
    if op == "DFM EMPTY" and isinstance(expr, ast.DRCOp):
        selector = expr.operands[0] if expr.operands else None
        if isinstance(selector, ast.NumberLiteral) and type(selector.value) is int:
            return {1: "polygon", 2: "edge", 3: "error"}.get(selector.value)
        return None
    if isinstance(expr, ast.DRCOp) and op in dimensional_operands.OPS:
        return dimensional_operands.output_kind(expr)
    if op == "DFM SPACE":
        if any(isinstance(x, ast.EdgeDirectedLayer) for x in expr.operands):
            return "edge"
        return "polygon" if any(f.kind == "REGION" for f in expr.modifiers) else "error"
    if op in {"STAMP", "RECTANGLES", "DFM RECTANGLES", "RECTANGLE ENCLOSURE", "DFM FILL", "DFM PROPERTY SINGLETON", "DFM PROPERTY NET"}:
        return "polygon"
    if op == "DFM DIRECTION":
        return "edge"
    if op == "DFM SHIFT EDGE":
        return "edge" if isinstance(expr.operands[0], ast.EdgeDirectedLayer) else "error"
    if isinstance(expr, ast.DRCOp) and op in POLYGON_CONTRACTS:
        return "polygon"
    if op in {"WITH NEIGHBOR", "NOT WITH NEIGHBOR"}:
        return "error" if any(isinstance(f, ast.GeometryOption) and f.kind == "CENTERS" and
                              any(c.kind == "TIE" for c in f.arguments) for f in expr.modifiers) else "polygon"
    if op in EDGE_SELECTIONS:
        return "polygon" if EDGE_SELECTIONS[op] == "count" else "edge"
    if op in {"ANGLE", "NOT ANGLE", "CONVEX EDGE", "DFM OR EDGE", "DFM SEGMENT"}:
        return "edge"
    if op in {"EXPAND EDGE", "DFM CONTOUR", "DFM MERGE", "DFM DEANGLE", "DFM PARTITION",
              "DFM CREATE LAYER POLYGONS", "DFM CIRCLE GENERATE", "DFM GCA", "DFM JOGCLEAN",
              "DFM STRIPE", "DFM TRANSFORM"}:
        return "polygon"
    if op in {"MAGNIFY", "DEANGLE", "EXPAND TEXT", "DFM EXPAND EDGE", "SHIFT", "SNAP", "DFM GROW", "RECTANGLE", "NOT RECTANGLE", "SIZE", "OR", "INSIDE CELL", "DFM ANALYZE", "DFM PITCH", "DFM SIZE", "DFM WRAP", "DFM READ",
              "DFM TEXT", "DFM PROPERTY MERGE", "PUSH", "GROW", "SHRINK", "EXTENTS", "EXTENT", "EXTENT CELL", "EXTENT DRAWN", "WITH WIDTH", "NOT WITH WIDTH"}:
        return "polygon"
    if op == "OFFGRID DIRECTIONAL":
        owners = frozenset(r for fields in (expr.modifiers, shared)
                           for f,r in guarded_fields(fields, guards, region) if f.kind == "EDGE")
        level = coverage(owners, region)
        return "edge" if level == 2 else owners if level else "error"
    if op == "OFFGRID":
        flags = {f.kind for f in expr.modifiers if isinstance(f, ast.GeometryOption)}
        if not flags & {"EDGE", "REGION"}:
            return "error"
        if ("EDGE" in flags) != ("REGION" in flags):
            return "edge" if "EDGE" in flags else "polygon"
    return None


def scalar_fields(n):
    yield from n.operands[1:]
    for f in n.modifiers:
        if f.kind in {"REGION", "OFFSET"}:
            for x in f.arguments:
                if isinstance(x, ast.GeometryOption):
                    yield from x.arguments
                else:
                    yield x


def layer_fields(n):
    yield from n.operands[:1]
    for f in n.modifiers:
        if f.kind == "INSIDE OF LAYER":
            yield f.arguments[0]


def remember_layer(v, n, scope):
    name = n.name.upper()
    if v.expression_contexts and v.expression_contexts.needs_selection_layer_kinds:
        guards = v.symbol_table.guards
        expr = getattr(n, "expression", None)
        kind = "original" if isinstance(n, ast.LayerDef) else layer_type(v, scope, expr, remember=True)
        if v.expression_contexts.has_dfm_or:
            dfm_or.remember_source(v, scope, n)
        remember_fact(v.selection_layer_kinds, name, kind, scope, guards)
    if v.expression_contexts and name in v.expression_contexts.grid_layer_names:
        expr = getattr(n, "expression", None)
        guards = v.symbol_table.guards
        region = guards.resolve(scope.branch_path)
        if region is not None:
            if isinstance(n, ast.LayerDef):
                value = "polygon"
            elif _copy_or_alias(expr):
                value = _grid_type(kind)
            else:
                value = output_kind(expr, guards, region, v.expression_contexts.grid_shared.get(id(expr), ()))
            remember_fact(v.grid_layer_kinds, name, value, scope, guards)


def _resolve_kind(fact, owner, query):
    if isinstance(fact, frozenset):
        return ("error", None, "edge")[coverage(fact, query, within=owner)]
    return fact


def _copy_or_alias(expr):
    return (isinstance(expr, (ast.LayerRef, ast.StringLiteral)) or
            isinstance(expr, ast.UnaryOp) and expr.op == "COPY" or
            isinstance(expr, ast.DRCOp) and expr.op in {"ROTATE", "DFM SHIFT", dfm_copy.OP, dfm_or.OP})


def _grid_type(kind):
    return "polygon" if kind == "original" else None if kind == "invalid" else kind


def layer_lookup(v, scope):
    guards = v.symbol_table.guards
    region = guards.resolve(scope.branch_path)
    lookup = scoped_lookup(v.grid_layer_kinds, scope, guards, query=region, resolve=_resolve_kind)
    def kind(layer):
        if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
            return lookup(layer)
        if _copy_or_alias(layer):
            return _grid_type(layer_type(v, scope, layer))
        return _resolve_kind(output_kind(layer, guards, region), region, region) if region is not None else None
    return kind


def selection_layer_kind(v, scope, layer):
    kind = layer_type(v, scope, layer)
    return "error" if kind == "invalid" else kind


def copy_kind(v, scope, node, error=None):
    return dfm_copy.result_kind(node, lambda x: layer_type(v,scope,x), polygon_merge_state.copy_facets(v,scope), error)


def layer_type(v, scope, layer, *, remember=False):
    """Unlike a direct alias, an explicit COPY of an original produces a derived polygon."""
    derived = copied = False
    while ((isinstance(layer, ast.UnaryOp) and layer.op == "COPY") or
           (isinstance(layer, ast.DRCOp) and layer.op in {"ROTATE", "DFM SHIFT"})):
        derived = True
        copied |= isinstance(layer, ast.UnaryOp)
        layer = layer.operand if isinstance(layer, ast.UnaryOp) else layer.operands[0]
    guards = v.symbol_table.guards
    region = guards.resolve(scope.branch_path)
    if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
        kind = scoped_lookup(v.selection_layer_kinds, scope, guards, query=region, resolve=_resolve_kind)(layer)
    elif (isinstance(layer, ast.NumberLiteral) or isinstance(layer, ast.FuncCall) and layer.name.upper() in FUNCTIONS or
          isinstance(layer, ast.UnaryOp) and layer.op in {"+","-","~","!"} or
          isinstance(layer, ast.BinaryOp) and layer.op in {"+","-","*","/","%","^","&&","||"}):
        number = constant_number(layer, lookup=scoped_lookup(v.scalar_values, scope, guards))
        kind = numeric_layer_kind(layer, number)
    elif region is None:
        return None
    elif isinstance(layer, ast.DRCOp) and layer.op == dfm_copy.OP:
        kind = copy_kind(v, scope, layer)
    elif isinstance(layer, ast.DRCOp) and layer.op == dfm_or.OP:
        kind = dfm_or.result_kind(v, scope, layer)
    else:
        kind = output_kind(layer, guards, region, v.expression_contexts.grid_shared.get(id(layer), ()))
        if not remember or derived:
            kind = _resolve_kind(kind, region, region)
    if copied and kind in {"error", "invalid"}:
        return None  # The invalid COPY has no output kind for a subsequent operation.
    return "polygon" if derived and kind == "original" else kind


def validate(v, n, scope):
    number = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    kind = layer_lookup(v, scope)

    def check(x, code, *, positive=True, integer=True):
        value = constant_number(x, lookup=number, on_error=v.error)
        invalid = integer and not integral_operand(x, number)
        if value is not None:
            integral = value.is_integer() or (not isinstance(x, ast.NumberLiteral) and round(value) != 0 and
                        abs(value-round(value)) <= min(1e-8, 2*ulp(value)))
            invalid = invalid or integer and not integral or positive and value <= 0
        if invalid:
            label = "a positive integer" if positive and integer else "an integer" if integer else "a positive value"
            v.error("semantic.offgrid."+code, "Expected "+label, x)

    for x in n.operands[1:]:
        check(x, "resolution")
    seen = set()
    input_kind = kind(n.operands[0]) if n.operands else None
    if input_kind == "error":
        v.error("semantic.offgrid.layer_kind", "OFFGRID requires polygon or edge input", n.operands[0])
    flags = {f.kind for f in n.modifiers}
    for f in n.modifiers:
        key = f.kind
        if key != "OFFSET" and key in seen or key in {"EDGE","REGION","HINT"} and seen & {"EDGE","REGION","HINT"}:
            v.error("semantic.offgrid.option", "Repeated or incompatible OFFGRID output or option", f)
        if input_kind == "polygon" and ((key == "CENTERS" and "EDGE" in seen) or (key == "EDGE" and "CENTERS" in seen)):
            v.error("semantic.offgrid.layer_kind", "EDGE and CENTERS together require edge input", f)
        if key == "INSIDE OF LAYER" and kind(f.arguments[0]) in {"edge","error"}:
            v.error("semantic.offgrid.layer_kind", "The restriction must be a polygon layer", f.arguments[0])
        if key == "REGION":
            if input_kind == "edge" and "CENTERS" not in flags:
                v.error("semantic.offgrid.layer_kind", "REGION on edge input requires CENTERS", f)
            if f.arguments:
                check(f.arguments[0], "region", integer=False)
        if key == "OFFSET":
            for x in f.arguments:
                if isinstance(x, ast.GeometryOption):
                    if input_kind == "polygon":
                        v.error("semantic.offgrid.layer_kind", "Directional displacement requires edge input", x)
                    check(x.arguments[0], "offset")
                else:
                    check(x, "offset", positive=False)
        seen.add(key)
