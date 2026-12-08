"""DFM edge translation and expansion with property-valued distances."""

from . import ast, dimensional_operands
from .measurement_fields import argument, head, phrase, resume_before_field
from .offgrid import layer_lookup, selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

SHIFT, EXPAND, DIRECTION = "DFM SHIFT EDGE", "DFM EXPAND EDGE", "DFM DIRECTION"
OPS = {SHIFT, EXPAND, DIRECTION}
_MANHATTAN = {"LEFT","RIGHT","UP","DOWN","HORIZONTAL","VERTICAL","ORTHOGONAL"}
_FACING = _MANHATTAN | {"A45","A135","A225","A315","POS45","NEG45"}
_FACING_KEYS = _FACING | {"EXTEND","BY","INPLACE"}
_DIRECTION = {"INSIDE", "OUTSIDE"}
_SELECT = {"LEFT", "RIGHT", "ALL"}
_KEYS = _DIRECTION | {"EXTEND", "OFFSET", "SINGLE", "FLIP", "CONFLICTS", "BOTH", "ENDSONLY"}
_RESERVED = _KEYS | _SELECT | {"PRODUCED", "BY"}
_EXPAND = _DIRECTION | {"EXTEND", "OFFSET", "CORNER", "UNMERGED"}
_EXPAND_RESERVED = _EXPAND | {"BY", "FILL", "FACTOR"}


def _property(p, i):
    p.pos = i+1
    return p._finish_node(ast.DfmPropertyLabel(p.tokens[i].value), i)


def _value(p, key, heads):
    i = p._next_non_newline_index()
    if p.tokens[i].type == T.STRING and not p._field_definition(i):
        return _property(p, i)
    return argument(p, heads, key, "a distance or quoted property", numeric=True, keep_next=True)


def _facing(p, loc):
    resume_before_field(p,1,_FACING)
    layer = argument(p,_FACING_KEYS,DIRECTION,"a polygon or edge layer",layer=True,keep_next=True)
    i = p._next_non_newline_index()
    if not head(p,i,_FACING):
        p._field_error("DFM DIRECTION requires a direction",i)
    p.pos = i+1
    fields = [p._finish_node(ast.GeometryOption(p.tokens[i].value,[]),i)]
    seen = set()
    while head(p,i := p._next_non_newline_index(),_FACING_KEYS):
        key = p.tokens[i].value
        if key not in {"EXTEND","INPLACE"} or key in seen:
            p._field_error("Unexpected "+key+" after DFM DIRECTION direction",i)
        seen.add(key)
        p.pos = i+1
        args = []
        if key == "EXTEND":
            j = p._next_non_newline_index()
            if not head(p,j,{"BY"}):
                p._field_error("EXTEND requires BY",j)
            p.pos = j+1
            key = "EXTEND BY"
            args.append(_value(p,key,_FACING_KEYS))
        fields.append(p._finish_node(ast.GeometryOption(key,args),i))
    return ast.DRCOp(DIRECTION,[layer],[],fields,**loc)


def parse(p, op, loc):
    if op == DIRECTION:
        return _facing(p,loc)
    expand = op == EXPAND
    keys, reserved = (_EXPAND, _EXPAND_RESERVED) if expand else (_KEYS, _RESERVED)
    resume_before_field(p, 1, _DIRECTION)
    i = p._next_non_newline_index()
    if not expand and p.tokens[i].raw == "[":
        p.pos = i
        layer = dimensional_operands.read(p)
    else:
        layer = argument(p, reserved, op, "an input layer", layer=True, keep_next=True)
    i = p._next_non_newline_index()
    if not head(p, i, _DIRECTION):
        p._field_error(op+" requires INSIDE BY or OUTSIDE BY", i)
    fields, seen = [], set()
    while head(p, i, keys):
        key = p.tokens[i].value
        if key in _DIRECTION and fields:
            j = p._next_non_newline_index(i+1)
            if not head(p, j, {"BY"}):
                if (p.tokens[j].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or
                        p.tokens[j].raw in {")", "}"} or p._field_definition(j)):
                    p._field_error(op+" requires BY after "+key, i)
                break  # An enclosing infix INSIDE or OUTSIDE owns its layer.
        slot = "direction" if key in _DIRECTION and not expand else key
        if slot in seen:
            p._field_error(op+" repeats "+slot, i)
        seen.add(slot)
        args = []
        p.pos = i+1
        if key in _DIRECTION or key == "EXTEND":
            if not expand and key == "EXTEND" and p._take_field_token(T.IDENT, "PRODUCED"):
                key += " PRODUCED"
            phrase(p, ("BY",), key)
            key += " BY"
            args.append(_value(p, key, reserved))
        elif key == "CORNER":
            phrase(p, ("FILL",), key)
            key = "CORNER FILL"
        elif key in {"OFFSET", "ENDSONLY"}:
            args.append(_value(p, key, reserved))
            if key == "ENDSONLY":
                j = p._next_non_newline_index()
                if head(p, j, _SELECT):
                    p.pos = j+1
                    args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
                elif p.tokens[j].type == T.STRING and not p._field_definition(j):
                    args.append(_property(p, j))
                else:
                    p._field_error("ENDSONLY requires LEFT, RIGHT, ALL or a quoted property", j)
        fields.append(p._finish_node(ast.GeometryOption(key, args), i))
        i = p._next_non_newline_index()
    return ast.DRCOp(op, [layer], [], fields, **loc)


def fact_fields(op):
    layer = op.operands[0]
    yield "layer", layer.layer if isinstance(layer, ast.EdgeDirectedLayer) else layer
    for f in op.modifiers:
        if f.arguments and not isinstance(f.arguments[0], ast.DfmPropertyLabel):
            yield "scalar", f.arguments[0]


def validate(v, op, scope):
    layer = op.operands[0]
    if op.op == DIRECTION:
        if selection_layer_kind(v,scope,layer) == "error":
            v.error("semantic.dfm_direction.layer_kind","DFM DIRECTION requires a polygon or edge layer",layer)
        mode = op.modifiers[0].kind
        for f in op.modifiers[1:]:
            if f.kind != "EXTEND BY":
                continue
            if mode not in _MANHATTAN:
                v.error("semantic.dfm_direction.extend","EXTEND BY requires a Manhattan direction",f)
            val = f.arguments[0]
            if isinstance(val,ast.DfmPropertyLabel):
                if not val.name:
                    v.error("semantic.dfm_direction.property","Expected a nonempty DFM property name",val)
            else:
                constant_number(val,lookup=scoped_lookup(v.scalar_values,scope,v.symbol_table.guards),on_error=v.error)
        return
    directed = isinstance(layer, ast.EdgeDirectedLayer)
    input_layer = layer.layer if directed else layer
    kind = layer_lookup(v, scope)(input_layer)
    expand = op.op == EXPAND
    prefix = "semantic.expand_edge." if expand else "semantic.shift_edge."
    if kind == "polygon":
        v.error(prefix+"layer_kind", op.op+" requires a derived edge or error layer", input_layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    seen = set()
    for f in op.modifiers:
        key = f.kind
        if expand:
            if (key == "CORNER FILL" and seen & {"EXTEND BY", "OFFSET"} or
                    key in {"EXTEND BY", "OFFSET"} and "CORNER FILL" in seen):
                v.error(prefix+"corner", "CORNER FILL cannot be combined with EXTEND BY or OFFSET", f)
            if (key == "OFFSET" and {"INSIDE BY", "OUTSIDE BY"} <= seen or
                    key in {"INSIDE BY", "OUTSIDE BY"} and "OFFSET" in seen and seen & {"INSIDE BY", "OUTSIDE BY"}):
                v.error(prefix+"offset_direction", "OFFSET allows only one expansion direction", f)
        elif ((directed and key in {"OFFSET", "SINGLE", "EXTEND PRODUCED BY"})
                or (not directed and key in {"CONFLICTS", "BOTH", "ENDSONLY"})):
            v.error("semantic.shift_edge.output", key+" is not available in this output mode", f)
        elif (key == "SINGLE" and seen & {"OFFSET", "EXTEND PRODUCED BY"}
              or key in {"OFFSET", "EXTEND PRODUCED BY"} and "SINGLE" in seen
              or key in {"BOTH", "CONFLICTS"} and seen & {"BOTH", "CONFLICTS"}):
            v.error("semantic.shift_edge.conflict", key+" conflicts with an earlier output option", f)
        elif key == "ENDSONLY" and kind == "error":
            v.error("semantic.shift_edge.ends_input", "ENDSONLY requires derived edge input", input_layer)
        seen.add(key)
        for val in f.arguments:
            if isinstance(val, ast.DfmPropertyLabel):
                if not val.name:
                    v.error(prefix+"property", "Expected a nonempty edge property name", val)
            elif not isinstance(val, ast.GeometryOption):
                x = constant_number(val, lookup=lookup, on_error=v.error)
                if expand and key in {"INSIDE BY", "OUTSIDE BY"} and x is not None and x < 0:
                    v.error(prefix+"distance", "Expansion distance cannot be negative", val)
