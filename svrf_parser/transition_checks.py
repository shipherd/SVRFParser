"""Static checks for transition clauses; dynamic values and layout data stay unresolved."""

from . import ast, via_redundancy
from .measurement_fields import check_interval
from .name_syntax import layer_operand_key
from .numeric_expression import integral_operand
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup
from .transition_syntax import LEGACY, OP, arguments

_POSITIVE = {"SPACE1","SPACE2","SPACE3","MINEDGE1","MINEDGE2","SIZE3","RECT","SQUARE","EUCLIDIAN","DBLSPACE"}
_SLOTS = dict.fromkeys(("OUTPUT1","OUTPUT2","OUTPUT3"),"output") | dict.fromkeys(
    ("FOLLOW1","FOLLOW2"),"follow") | dict.fromkeys(("DOUBLEVIAS","COVERVIAS"),"via mode") | dict.fromkeys(
    ("INSIDE OF","INSIDE OF EXTENT","INSIDE OF LAYER"),"inside")


def _ranges(field, number, issue):
    intervals = []
    for i, r in enumerate(field.arguments):
        args = r.arguments
        lo = number(args[0])
        bounded = not isinstance(args[1],ast.TransitionClause)
        hi = number(args[1]) if bounded else float("inf")
        if not bounded and i+1 < len(field.arguments):
            issue("range","An unbounded RANGE must be last",r)
        if lo is not None and lo < 0 or hi is not None and hi < 0:
            issue("range","RANGE bounds cannot be negative",r)
        elif lo is not None and hi is not None:
            if hi <= lo:
                issue("range","RANGE must have positive width",r)
            else:
                intervals.append((lo,i,hi,r))
    end = float("-inf")
    for lo,_,hi,r in sorted(intervals):
        if lo < end:
            issue("range","RANGE interiors cannot overlap",r)
        end = max(end,hi)


def validate(v, op, scope):
    lookup = scoped_lookup(v.scalar_values,scope,v.symbol_table.guards)
    layer = layer_lookup(v,scope)
    def number(x):
        return constant_number(x,lookup=lookup)
    def issue(code,msg,site):
        v.error("semantic.transition."+code,msg,site)
    def polygon(x):
        if (kind := layer(x)) is not None and kind != "polygon":
            issue("layer_kind","DFM TRANSITION requires a polygon layer here",x)
    def unique(fields):
        seen = set()
        for f in fields:
            if f.kind in {None,"GOOD","RANGE","VIAMSPACE"}:
                continue
            slot = _SLOTS.get(f.kind,f.kind)
            if slot in seen:
                issue("option","Repeated or conflicting transition option",f)
            seen.add(slot)
        return seen

    fields = op.modifiers
    root = unique(fields)
    for x in op.operands:
        polygon(x)
    lo,hi,cut = map(layer_operand_key,op.operands)
    if lo is not None and hi == lo:
        issue("layer","The two interconnect layers must differ",op.operands[1])
    regions = 0
    for f in fields:
        if f.kind in LEGACY and "USEVIAS" in root:
            issue("variant","Legacy dimensions cannot be combined with USEVIAS",f)
        if f.kind == "VIAMSPACE":
            regions += 1
            if regions > 3:
                issue("option","At most three VIAMSPACE regions are allowed",f)
        if f.kind in {"VIAENC1","VIAENC2"} and cut is not None and layer_operand_key(f.arguments[0]) == cut:
            issue("layer","VIAENC requires a cut layer other than the insertion layer",f.arguments[0])
        if f.kind == "USEVIAS":
            for x in f.arguments:
                via_redundancy.record_transition(v,x.value,x,scope)
        if f.kind == "START":
            check_interval(v,f.arguments,"semantic.transition.interval",lookup)
        if f.kind in {"WIDTHENC1","WIDTHENC2"}:
            _ranges(f,number,issue)
        for c in f.walk():
            if not isinstance(c,ast.TransitionClause):
                continue
            children = [x for x in c.arguments if isinstance(x,ast.TransitionClause)]
            slots = unique(children)
            if c.kind == "SPACE3":
                modes = int(not isinstance(c.arguments[0],ast.TransitionClause)) + bool(slots & {"RECT","SQUARE"}) + ("EUCLIDIAN" in slots)
                if modes > 1:
                    issue("option","Choose scalar, rectangular/square, or radial via spacing",c)
            if c.kind == "RDB":
                if "ONLY" in slots and "output" in root:
                    issue("option","RDB ONLY cannot be combined with OUTPUT",c)
                if "BY CELL" in slots and slots & {"WINDOW","inside"}:
                    issue("option","BY CELL cannot be combined with a reporting region",c)
            if c.kind == "FSPACE":
                a,b = map(number,c.arguments)
                if a is not None and b is not None and a >= b:
                    issue("range","FSPACE must have positive width",c)
            for role,x in arguments(c):
                if isinstance(x,ast.TransitionClause):
                    continue
                if role == "layer":
                    polygon(x)
                elif c.kind == "MAXIMUM":
                    value = number(x)
                    if not integral_operand(x,lookup) or value is not None and (value < 0 or not value.is_integer()):
                        issue("maximum","RDB MAXIMUM requires a nonnegative integer or ALL",x)
                elif c.kind in _POSITIVE or c.kind in {"ENC1","ENC2"}:
                    value = number(x)
                    if value is None:
                        continue
                    if c.kind in _POSITIVE and value <= 0:
                        issue("dimension","Transition spacing or size must be positive",x)
                    elif c.kind in LEGACY and value < 0:
                        issue("dimension","Via enclosure cannot be negative",x)
