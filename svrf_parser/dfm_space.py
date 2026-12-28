"""Directional distance checks with optional edge output and shielding."""

from . import ast, dimensional_operands
from .measurement_fields import argument, bounds, check_measurement_bounds, head, no_extra_field, phrase
from .name_syntax import layer_operand_key
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC

OP = "DFM SPACE"
_COMPARE = PARSER_SPEC.table("comparison_symbols")
_METHODS = {"EXT", "INT", "ENC"}
_AXES = {"HORIZONTAL", "VERTICAL"}
_TAIL = {"REGION", "RECTANGLE_FILTER", "COUNT", "BY", "MEASURE", "NOT", "CONNECTED", "GRID"}
_WORDS = _TAIL | _AXES | {"ALL"}
_CODE = "semantic.dfm_space."


def _input(p):
    i = p._next_non_newline_index()
    if p.tokens[i].raw in {"[", "("}:
        p.pos = i
        return dimensional_operands.read(p, dimensional=True)
    return argument(p, _WORDS, OP, "an input layer", layer=True, keep_next=True)


def parse(p, loc):
    layers = [_input(p)]
    if p.tokens[p._next_non_newline_index()].raw not in _COMPARE:
        layers.append(_input(p))
    cs = bounds(p, _WORDS, OP, numeric=True, keep_next=True)
    if not cs:
        p._field_error(OP + " requires a distance constraint")
    i = p._next_non_newline_index()
    if head(p, i, {"ALL"}):
        p.pos = i + 1
        method = "ALL"
    elif head(p, i, {"BY"}) and head(p, j := p._next_non_newline_index(i + 1), _METHODS):
        p.pos = j + 1
        method = "BY " + p.tokens[j].value
    else:
        p._field_error(OP + " requires BY EXT, BY INT, BY ENC or ALL", i)
    fields = [p._finish_node(ast.GeometryOption(method, []), i)]
    seen = set()
    while head(p, i := p._next_non_newline_index(), _WORDS):
        word = kind = p.tokens[i].value
        if word == "NOT" and not head(p, p._next_non_newline_index(i + 1), {"CONNECTED"}):
            break
        if word == "ALL" or word in _AXES and seen and not (word == "VERTICAL" and seen == {"HORIZONTAL"}):
            p._field_error("Unexpected " + word + " after " + OP + " method", i)
        if word == "RECTANGLE_FILTER" and fields[-1].kind != "REGION":
            p._field_error("RECTANGLE_FILTER must follow REGION", i)
        slot = "CONNECTED" if word == "NOT" else word
        if slot in seen:
            p._field_error("Repeated DFM SPACE " + slot, i)
        seen.add(slot)
        p.pos = i + 1
        args = []
        if word == "COUNT":
            args = bounds(p, _WORDS, word, numeric=True, keep_next=True)
            if not args:
                p._field_error("COUNT requires a shielding constraint")
        elif word == "BY":
            phrase(p, ("LAYER",), word)
            kind = "BY LAYER"
            args.append(argument(p, _WORDS, kind, "a shielding layer", layer=True, keep_next=True))
        elif word in {"MEASURE", "NOT"}:
            suffix = "ALL" if word == "MEASURE" else "CONNECTED"
            phrase(p, (suffix,), word)
            kind += " " + suffix
        elif word == "GRID":
            args.append(argument(p, _WORDS, kind, "a step", numeric=True, keep_next=True))
        fields.append(p._finish_node(ast.GeometryOption(kind, args), i))
    no_extra_field(p, OP)
    return ast.DRCOp(OP, layers, cs, fields, **loc)


def _layer(x):
    return x.layer if isinstance(x, ast.EdgeDirectedLayer) else x


def fact_fields(op):
    yield from (("layer", _layer(x)) for x in op.operands)
    yield from (("scalar", c.value) for c in op.constraints)
    for f in op.modifiers:
        if f.kind != "BY LAYER":
            yield from (("scalar", x) for x in f.arguments)


def _constraint(v, cs, lookup):
    check_measurement_bounds(v, cs, lookup, _CODE + "range", "Expected a non-negative bound", _CODE + "interval")
    if len(cs) == 1 and cs[0].op not in {"<", "<=", "=="}:
        v.error(_CODE + "upper_bound", "DFM SPACE requires an upper bound", cs[0])


def _filter_input(layer, horizontal, lookup):
    if not dimensional_operands.implicit_layer(layer):
        return True
    if not isinstance(layer, ast.ConstrainedExpr) or getattr(layer.expr, "op", None) != "ANGLE":
        return False
    if len(layer.constraints) != 1 or layer.constraints[0].op != "==":
        return False
    angle = constant_number(layer.constraints[0].value, lookup=lookup)
    return angle is None or angle == (90 if horizontal else 0)


def validate(v, op, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    inputs = [_layer(x) for x in op.operands]
    fields = {m.kind: m for m in op.modifiers}
    directed = False
    for operand, layer in zip(op.operands, inputs):
        if isinstance(operand, ast.EdgeDirectedLayer):
            if operand.mode != "positive" or directed:
                v.error(_CODE + "edge_output", "Only one positive edge selector is allowed", operand)
            directed = True
        if selection_layer_kind(v, scope, layer) == "error":
            v.error(_CODE + "layer_kind", "DFM SPACE requires polygon or edge inputs", layer)
    _constraint(v, op.constraints, lookup)
    if directed and "REGION" in fields:
        v.error(_CODE + "region", "REGION cannot be used with edge output", fields["REGION"])
    if "BY ENC" in fields and len(inputs) != 2:
        v.error(_CODE + "enclosure", "BY ENC requires two input layers", fields["BY ENC"])
    if "COUNT" in fields:
        _constraint(v, fields["COUNT"].arguments, lookup)
    if "BY LAYER" in fields:
        ref = fields["BY LAYER"].arguments[0]
        names = [layer_operand_key(x) for x in inputs]
        key = layer_operand_key(ref)
        if len(inputs) != 2 or (key is not None and None not in names and key not in names):
            v.error(_CODE + "shield", "BY LAYER must select one of two inputs", ref)
    if "GRID" in fields:
        step = fields["GRID"].arguments[0]
        value = constant_number(step, lookup=lookup, on_error=v.error)
        if value is not None and value <= 0:
            v.error(_CODE + "grid", "GRID requires a positive step", step)
    if "RECTANGLE_FILTER" in fields:
        valid = (len(inputs) == 1 and "BY INT" in fields and len(fields.keys() & _AXES) == 1 and len(fields) == 4)
        layer = inputs[0]
        if valid and selection_layer_kind(v, scope, layer) == "edge":
            valid = _filter_input(layer, "HORIZONTAL" in fields, lookup)
        if not valid:
            v.error(_CODE + "filter", "RECTANGLE_FILTER requires a one-axis BY INT region on one input",
                    fields["RECTANGLE_FILTER"])
