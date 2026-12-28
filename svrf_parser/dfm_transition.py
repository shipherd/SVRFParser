"""Transition fields retain their nesting, including unnamed numeric table rows."""

from . import ast
from .measurement_fields import argument, bounds, guard_count, head, keep_infix_line, no_extra_field, phrase, resume_before_field
from .tokens import TokenType as T
from .transition_syntax import COMMON, FORMATS, LEGACY, OP, ROOTS

_METAL = {"METALSPACE", "ENDTOEND", "ENDTOLINE", "DENSELINEEND", "EUCLIDIAN"}
_DIR = {"HORIZ","VERT"}
_CUT = {"RECT","SQUARE","EUCLIDIAN","DBLSPACE","VIASPACE"}
_ADJACENT = {"ADJACENTEDGE1","ADJACENTEDGE2","ADJACENTEND1","ADJACENTEND2"}


def _key(p, choices):
    i = p._next_non_newline_index()
    if not head(p,i,choices):
        return None
    key = p.tokens[i].value
    if key in {"INSIDE","BY"}:
        tail = "OF" if key == "INSIDE" else "CELL"
        if not head(p,p._next_non_newline_index(i+1),{tail}):
            return None
    return key


def _field(p, start, kind, args):
    return p._finish_node(ast.TransitionClause(kind,args),start)


def _arg(p, owner, *, optional=False, layer=False):
    return argument(p,FORMATS,owner,"a layer" if layer else "a number",layer=layer,numeric=not layer,
                    optional=optional,bp=50,keep_next=True)


def _fixed(p, key, sig):
    args = []
    for typ in sig:
        x = _arg(p,key,optional=typ=="o",layer=typ=="l")
        if x is not None:
            args.append(x)
    return args


def _rows(p, owner, width, *, forbidden=False):
    rows = []
    while True:
        i = p._next_non_newline_index()
        x = _arg(p,owner,optional=bool(rows))
        if x is None:
            return rows
        args = [x,*_fixed(p,owner,"n"*(width-1))]
        if forbidden and _key(p,{"FSPACE"}):
            args.append(_read(p,"FSPACE"))
        rows.append(_field(p,i,None,args))


def _directions(p, key, width):
    args = []
    while direction := _key(p,_DIR):
        i=p._next_non_newline_index()
        p.pos=i+1
        values=_rows(p,direction,width,forbidden=width==3)
        args.append(_field(p,i,direction,values))
    return args or _rows(p,key,width,forbidden=width==3)


def _children(p, allowed):
    args=[]
    while k:=_key(p,allowed):
        args.append(_read(p,k))
    return args


def _choice(p, owner, choices, *, optional=False):
    k=_key(p,choices)
    if k:
        return [_read(p,k)]
    if optional:
        return []
    p._field_error(owner+" requires "+" or ".join(sorted(choices)))


def _via_names(p):
    args=[]
    while True:
        i=p._next_non_newline_index()
        t=p.tokens[i]
        if (t.type not in {T.IDENT,T.STRING,T.NUMBER} or head(p,i,FORMATS) or p._field_definition(i)
                or keep_infix_line(p,i,"USEVIAS") or i!=p.pos and p._field_starts_statement(i)):
            break
        p.pos=i
        value=p._parse_name(preserve_case=True)
        args.append(p._finish_node(ast.StringLiteral(value),i))
    if not args:
        p._field_error("USEVIAS requires a via specification name")
    return args


def _read(p, key):
    i=p._next_non_newline_index()
    p.pos=i+1
    sig=FORMATS[key]
    if sig is not None:
        args=_fixed(p,key,sig)
    elif key=="USEVIAS":
        args=_via_names(p)
    elif key in {"SPACE1","SPACE2"}:
        args=[_arg(p,key),*_children(p,_METAL)]
    elif key=="SPACE3":
        args=[]
        if not _key(p,{"RECT","SQUARE","EUCLIDIAN"}):
            args.append(_arg(p,key))
        while k:=_key(p,_CUT):
            if k=="EUCLIDIAN":
                j=p._next_non_newline_index()
                p.pos=j+1
                args.append(_field(p,j,k,[_arg(p,k)]))
            else:
                args.append(_read(p,k))
    elif key=="EUCLIDIAN":
        args=[]
    elif key in {"METALSPACE","SPECWIDTH1","SPECWIDTH2"}:
        args=_directions(p,key,3 if key=="METALSPACE" else 1)
    elif key in {"VIASPACE","ENDTOEND","ENDTOLINE"}:
        args=_rows(p,key,2 if key=="VIASPACE" else 3)
    elif key in {"VIAENC1","VIAENC2","RANGE"}:
        args=_fixed(p,key,"no" if key=="RANGE" else "l")
        goods=_children(p,{"GOOD"})
        if not goods:
            p._field_error(key+" requires GOOD")
        args+=goods
    elif key in {"WIDTHENC1","WIDTHENC2"}:
        args=_children(p,{"RANGE"})
        if not args:
            p._field_error(key+" requires RANGE")
    elif key in _ADJACENT:
        args=_fixed(p,key,"nn")
        if (x:=_arg(p,key,optional=True)) is not None:
            args.extend((x,_arg(p,key)))
    elif key in {"INNERVERTEX1","INNERVERTEX2","INNERVERTEXBELOW"}:
        args=[_arg(p,key,layer=True)] if key.endswith("BELOW") else []
        if _key(p,{"PROJECT"}):
            for word in ("PROJECT","IVCORNER","IVENCL"):
                args+=_choice(p,key,{word})
        else:
            args+=_fixed(p,key,"nnnn")
    elif key in {"FORBIDDENPITCH1","FORBIDDENPITCH2"}:
        args=_choice(p,key,{"SINGLE","DOUBLE"},optional=True)+_fixed(p,key,"nnn")
    elif key in {"MINENCAREA1","MINENCAREA2"}:
        args=[_arg(p,key),*_choice(p,key,{"MOVE","FILL"})]
    elif key=="DOUBLEVIAS":
        args=_children(p,{"LESSENC1","LESSENC2","NODUPLICATE"})
    elif key=="START":
        args=bounds(p,FORMATS,key,numeric=True,keep_next=True)
        if not args:
            p._field_error("START requires a constraint")
    elif key=="RDB":
        args=_choice(p,key,{"ONLY"},optional=True)
        j=p._next_non_newline_index()
        reserved=head(p,j,FORMATS) and p._compact_field_end(j,path=True)==j+1
        literal=None if reserved else p._literal_field(path=True)
        if literal is None:
            p._field_error("RDB requires a filename",j)
        args.append(p._finish_node(ast.StringLiteral(str(literal)),j))
        args+=_children(p,{"MAXIMUM","NOEMPTY","WINDOW","INSIDE","BY"})
    elif key=="MAXIMUM":
        args=_choice(p,key,{"ALL"},optional=True)
        if not args:
            guard_count(p, FORMATS, "RDB MAXIMUM")
            args=[_arg(p,key)]
    elif key=="WINDOW":
        args=_fixed(p,key,"no")+_choice(p,key,{"STEP"},optional=True)
    elif key=="INSIDE":
        phrase(p,("OF",),key)
        key="INSIDE OF"
        if p._take_field_token(T.IDENT,"EXTENT"):
            key+=" EXTENT"
            args=[]
        elif p._take_field_token(T.IDENT,"LAYER"):
            key+=" LAYER"
            args=[_arg(p,key,layer=True)]
        else:
            args=_fixed(p,key,"nnnn")
    elif key=="BY":
        phrase(p,("CELL",),key)
        key="BY CELL"
        args=_choice(p,key,{"NOPSEUDO"},optional=True)
    else:
        p._field_error(key+" requires its owning clause",i)
    return _field(p,i,key,args)


def parse(p,loc):
    layers,fields=[],[]
    for n in (3,2,1):
        resume_before_field(p,n,FORMATS)
        layers.append(_arg(p,OP,layer=True))
    while (k:=_key(p,ROOTS)) is not None:
        fields.append(_read(p,k))
    i=p._next_non_newline_index()
    if (k:=_key(p,FORMATS)) is not None and not (i!=p.pos and p._field_starts_statement(i)):
        p._field_error(k+" requires its owning clause",i)
    present={f.kind for f in fields}
    modern=bool(present-COMMON-LEGACY) or any(isinstance(x,ast.TransitionClause)
            for f in fields if f.kind in {"SPACE1","SPACE2","SPACE3"} for x in f.arguments)
    required=("SPACE1","SPACE2","SPACE3",*(("USEVIAS",) if modern else ("ENC1","ENC2","SIZE3")))
    if missing:=next((k for k in required if k not in present),None):
        keep_infix_line(p,i,OP,missing)
        p._field_error(OP+" requires "+missing,i)
    no_extra_field(p,OP)
    return ast.DRCOp(OP,layers,[],fields,**loc)
