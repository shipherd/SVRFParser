"""Parse defect models and validate their static parameters, not layout geometry."""

from . import ast
from .command_dictionary import match_tokens
from .measurement_fields import argument, head, phrase
from .scalar_values import constant_number
from .tokens import TokenType as T


OP = "DFM CRITICAL AREA"
MODES = frozenset({"SHORT", "OPENWIRE", "OPENUWIRE", "OPENVIA"})
_TAIL = {"EXCLUDE": "EDGE", "METRIC": "SQUARE", "REGION": "OCTAGONAL"}
_HEADS = MODES | _TAIL.keys() | {"S", "D", "OUTPUT", "POLYGONAL"}


def _field(p, i):
    if not head(p, i, _HEADS):
        return False
    tail = _TAIL.get(p.tokens[i].value)
    if tail and p.tokens[p._next_non_newline_index(i+1)].value == tail:
        return True
    if p.tokens[i].value == "EXCLUDE" and match_tokens(p.tokens,i):
        return False
    if i != p.pos:
        if p._segmenter.starts_infix_line(i) or tail and p._field_starts_statement(i):
            return False
    return True


def _arg(p, key, label, *, layer=False):
    i = p._next_non_newline_index()
    # Required positional values may themselves be named S or D.
    stops = _HEADS
    if head(p, i, {"S","D"}):
        j = p._next_non_newline_index(i+1)
        t = p.tokens[j]
        if (head(p,j,_HEADS) or t.type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT}
                or t.raw in {")","]","}"} or p._field_definition(j)):
            stops = ()
    return argument(p, stops, key, label, layer=layer, numeric=not layer)


def parse(p, loc):
    first = p._next_non_newline_index()
    prefix = head(p, first, MODES) and not head(p,p._next_non_newline_index(first+1),MODES)
    if prefix:
        p.pos = first+1
    primary = _arg(p, OP, "an input layer", layer=True)
    options = []

    def mode(i):
        key = p.tokens[i].value
        end = i+1
        args = []
        if key == "OPENVIA":
            j = p._next_non_newline_index()
            if j == p.pos or not p._segmenter.starts_infix_line(j):
                enclosure = argument(p,_HEADS,OP,"an enclosure layer",layer=True,optional=True)
                if (enclosure is None and p.tokens[j].type == T.IDENT and not head(p,j,_HEADS)
                        and not p._field_definition(j) and not match_tokens(p.tokens,j)
                        and _field(p,p._next_non_newline_index(j+1))):
                    # A directive prefix can be a layer name: OPENVIA Mask S 1.
                    p.pos = j
                    enclosure = _arg(p,OP,"an enclosure layer",layer=True)
                if enclosure is not None:
                    args.append(enclosure)
                    end = p.pos
        options.append(p._finish_node(ast.GeometryOption(key,args),i,end))

    if prefix:
        mode(first)
    else:
        i = p._next_non_newline_index()
        if not head(p,i,MODES):
            p._field_error(OP+" requires a failure mode",i)
        p.pos = i+1
        mode(i)
    while _field(p, i := p._next_non_newline_index()):
        key = p.tokens[i].value
        p.pos = i+1
        if key in MODES:
            mode(i)
            continue
        if key == "S":
            value = _arg(p,"S","a defect radius")
            j = p._next_non_newline_index()
            output = None
            if head(p,j,{"OUTPUT"}) and _field(p,j):
                p.pos = j+1
                output = p._finish_node(ast.GeometryOption("OUTPUT",[]),j)
            options.append(p._finish_node(ast.DefectRadius(value,output),i))
            continue
        if key == "OUTPUT":
            p._field_error("OUTPUT must immediately follow an S radius",i)
        args = []
        if key in _TAIL:
            phrase(p,(_TAIL[key],),key)
            key += " "+_TAIL[key]
        if key == "EXCLUDE EDGE":
            args.append(_arg(p,key,"an exclusion layer",layer=True))
        elif key == "D":
            args.append(_arg(p,key,"a defect depth"))
        options.append(p._finish_node(ast.GeometryOption(key,args),i))
    return ast.DRCOp(OP,[primary],[],options,**loc)


def validate(v, op):
    modes, seen = [], {}
    count, highest, selected = 0, None, False
    for f in op.modifiers:
        if isinstance(f, ast.DefectRadius):
            count += 1
            value = constant_number(f.value)
            if value is not None:
                if value < 0:
                    v.error("semantic.critical_area.radius", "A defect radius must be nonnegative", f.value)
                elif highest is not None and value < highest:
                    v.error("semantic.critical_area.order", "Defect radii must be ordered from smallest to largest", f.value)
                highest = value if highest is None else max(highest,value)
            if f.output is not None:
                if selected:
                    v.error("semantic.critical_area.output", "Only one defect radius may select OUTPUT", f.output)
                selected = True
        elif isinstance(f, ast.GeometryOption):
            if f.kind in MODES:
                if modes:
                    v.error("semantic.critical_area.mode", "Choose exactly one defect mode", f)
                modes.append(f)
            elif f.kind in seen:
                v.error("semantic.critical_area.duplicate", "Repeated defect analysis option", f)
            seen[f.kind] = f
            if f.kind == "D":
                x = constant_number(f.arguments[0])
                if x is not None and x < 0:
                    v.error("semantic.critical_area.depth", "Defect depth must be nonnegative", f.arguments[0])
    if not count:
        v.error("semantic.critical_area.missing_radius", "At least one S radius is required", modes[0] if modes else op)
    if len(modes) == 1:
        mode_name = modes[0].kind
        for f in op.modifiers:
            if not isinstance(f,ast.GeometryOption):
                continue
            if (f.kind in {"EXCLUDE EDGE","POLYGONAL"} and mode_name != "SHORT"
                    or f.kind == "METRIC SQUARE" and mode_name == "OPENVIA"):
                v.error("semantic.critical_area.option", f.kind+" is not available in "+mode_name, f)
