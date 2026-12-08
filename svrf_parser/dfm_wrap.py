"""Fill wrap modes, dimensions, edge selectors and keep-out layers."""

from . import ast
from .measurement_fields import argument, head, keep_infix_line, no_extra_value, phrase, resume_before_field
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup

OP = "DFM WRAP"
_MODES = {"1D", "2D", "ANCHOR_EDGES"}
_REQUIRED = ("wrap mode", "WIDTH", "RECTLENGTH", "ANCHORSPACE", "STEP")
_GAPS = {"ANCHORSPACE", "STEP"}
_ANGLES = {"45_ALSO", "45_ONLY"}
_KEYS = _MODES | _GAPS | {"WIDTH", "RECTLENGTH", "MINANCHOR", "MINLENGTH", "MINGAP",
                          "DISTRIBUTE", "EXTEND", "CORNER", "CONFLICT", "BLOCK"}
_HEADS = _KEYS | _ANGLES
_ORIENT = {"H": "HORIZONTAL", "V": "VERTICAL", "L": "LONG", "S": "SHORT"}
_DIRECTIONS = set(_ORIENT) | set(_ORIENT.values())


def _choice(p, owner, allowed, *, optional=False):
    i = p._next_non_newline_index()
    if not head(p, i, allowed):
        if optional:
            return None
        p._field_error(f"{owner} requires a valid choice", i)
    p.pos = i+1
    word = p.tokens[i].value
    return p._finish_node(ast.GeometryOption(_ORIENT.get(word,word), []), i)


def _number(p, key, *, optional=False):
    if not optional:
        resume_before_field(p, 1, _HEADS)
    return argument(p, _HEADS, key, "a numeric value", numeric=True, optional=optional, keep_next=True)


def _field(p, i, key):
    args = []
    if key in {"1D", "2D"}:
        choices = {"H", "V", "HORIZONTAL", "VERTICAL"} if key=="1D" else _DIRECTIONS
        args.append(_choice(p,key,choices))
    elif key == "ANCHOR_EDGES":
        for remaining in (2,1):
            resume_before_field(p, remaining, _HEADS)
            args.append(argument(p, _HEADS, key, "an edge layer", layer=True, keep_next=True))
        if angle := _choice(p, key, _ANGLES, optional=True):
            args.append(angle)
    elif key in {"CORNER", "CONFLICT"}:
        choices = {"OVERLAP","BALANCED","EMPTY"} if key=="CORNER" else {"DEFAULT","CENTER","REMOVE"}
        args.append(_choice(p,key,choices))
    elif key == "RECTLENGTH" and (maximum := _choice(p,key,{"MAX"},optional=True)):
        args.append(maximum)
    elif key == "BLOCK":
        args.append(_number(p,key))
        # The required polygon may itself be named BLOCK.
        args.append(argument(p, _HEADS-{"BLOCK"}, key, "a block layer", layer=True, keep_next=True))
    else:
        if key == "EXTEND":
            phrase(p, ("BY",), key)
            key = "EXTEND BY"
        args.append(_number(p, key))
        if key in _GAPS and (second := _number(p, key, optional=True)) is not None:
            args.append(second)
    return p._finish_node(ast.GeometryOption(key, args), i)


def parse(p, loc):
    resume_before_field(p, 2, _HEADS)
    layer = argument(p, _HEADS, OP, "an anchor layer", layer=True, keep_next=True)
    count = _number(p, OP)
    fields, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        missing = next((k for k in _REQUIRED if k not in seen), None)
        extend_by = head(p,i,{"EXTEND"}) and head(p,p._next_non_newline_index(i+1),{"BY"})
        if not extend_by and keep_infix_line(p, i, OP, missing):
            break
        if not head(p, i, _HEADS):
            if missing:
                p._field_error(f"{OP} requires {missing}", i)
            break
        key = p.tokens[i].value
        slot = "wrap mode" if key in _MODES else key
        if key in _ANGLES:
            p._field_error(key+" requires ANCHOR_EDGES", i)
        if slot in seen:
            p._field_error(f"{OP} repeats {slot}", i)
        p.pos = i+1
        fields.append(_field(p,i,key))
        seen.add(slot)
    no_extra_value(p, OP)
    return ast.DRCOp(OP, [layer,count], [], fields, **loc)


def fact_fields(op):
    yield "layer", op.operands[0]
    yield "scalar", op.operands[1]
    for f in op.modifiers:
        for i,x in enumerate(f.arguments):
            if not isinstance(x, ast.GeometryOption):
                yield ("layer" if f.kind=="ANCHOR_EDGES" or f.kind=="BLOCK" and i==1 else "scalar"), x


def validate(v, op, scope):
    kind = layer_lookup(v,scope)
    number = scoped_lookup(v.scalar_values,scope,v.symbol_table.guards)
    def scalar(node):
        return constant_number(node, lookup=number, on_error=v.error)
    def check_layer(node, allowed):
        if (k := kind(node)) is not None and k!=allowed:
            label = "an edge" if allowed=="edge" else "a polygon"
            v.error("semantic.wrap.layer_kind",f"DFM WRAP requires {label} layer here",node)
    check_layer(op.operands[0],"polygon")
    scalar(op.operands[1])
    one_d = any(f.kind=="1D" for f in op.modifiers)
    for f in op.modifiers:
        args=f.arguments
        if f.kind=="ANCHOR_EDGES":
            for x in args[:2]:
                check_layer(x,"edge")
        elif f.kind=="BLOCK":
            check_layer(args[1],"polygon")
            if (x := scalar(args[0])) is not None and x<0:
                v.error("semantic.wrap.block_distance","BLOCK distance cannot be negative",args[0])
        elif f.kind in _GAPS:
            if len(args)==2 and not one_d:
                v.error("semantic.wrap.end_space","Separate end spacing requires 1D",args[0])
            for a in args:
                if (x := scalar(a)) is not None and x<=0:
                    v.error("semantic.wrap.spacing","Wrap spacing must be positive",a)
        elif f.kind=="DISTRIBUTE":
            if (x := scalar(args[0])) is not None and x not in {0,2,3,4,5,6}:
                v.error("semantic.wrap.distribute","DISTRIBUTE requires mode 0, 2, 3, 4, 5 or 6",args[0])
        elif not isinstance(args[0], ast.GeometryOption):
            scalar(args[0])
