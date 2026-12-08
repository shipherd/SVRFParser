"""Layout-wide bounding box operations (distinct from per-polygon EXTENTS)."""

from . import ast
from .layout_cell_lists import check_exact_list, regex_suffix
from .measurement_fields import argument, atom_end, head, phrase
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

OPS = {"EXTENT", "EXTENT DRAWN", "EXTENT CELL"}
_DRAWN = {"ORIGINAL", "IGNORE"}
_CELL = {"LIST", "ORIGINAL", "MAPPED", "OCCUPIED", "OVER", "UNDER", "RING",
         "WITH", "MATCH", "GOLDEN", "WINDOW", "PRESERVE"}
_SIZE = {"OVER", "UNDER", "RING"}


def _key(p, i, keys):
    if not head(p, i, keys):
        return None
    key = p.tokens[i].value
    if key == "WITH" and not head(p, p._next_non_newline_index(i+1), {"MATCH"}):
        return None  # WITH WIDTH, WITH NEIGHBOR, etc. belong to the outer expression.
    return key


def _candidate(p, i, keys, *, signed=False, grouped=False, prefix=False):
    t = p.tokens[i]
    if (p._field_definition(i) or _key(p, i, keys) or
            t.type not in {T.IDENT,T.NUMBER,T.STRING} and
            not (t.raw == "$" or grouped and t.raw == "(" or signed and t.raw in {"+","-"})):
        return False
    qualified = t.type == T.IDENT and p.tokens[i+1].raw in {":","::"}
    if t.type == T.IDENT and not qualified:
        if t.value == "BY" or (not prefix or i != p.pos) and (
                p._field_starts_statement(i) or t.value in p._segmenter.config.expression_operator_words):
            return False
    if i != p.pos and p._segmenter.starts_infix_line(i):
        end = atom_end(p,i)
        return end is not None and bool(_key(p,p._next_non_newline_index(end),keys))
    return True


def _layer(p, i):
    p.pos = i
    signed = p.tokens[i].raw in {"+","-"}
    return p._parse_expression(50,context="scalar" if signed else "layer")


def original_layer_list(p, keys, stop=None):
    layers = []
    i = p._next_non_newline_index()
    while _candidate(p,i,keys,signed=True,grouped=True) and not (stop and stop(p,i)):
        layers.append(_layer(p,i))
        i = p._next_non_newline_index()
    return layers


def _name(p, i, *, list_name=False):
    p.pos = i
    if p.tokens[i].type == T.STRING:
        return p._parse_selection_name(set(),True)
    end = p._compact_field_end(i)
    val = "".join(t.raw for t in p.tokens[i:end])
    if not list_name:
        for j in range(i,end):
            if p.tokens[j].raw in {"*","/"}:
                p._field_error("EXTENT CELL wildcard and regex patterns must be quoted",j)
        if val=="$":
            p._field_error("EXTENT CELL requires a string variable name after $",i)
    p.pos = end
    return p._finish_node(ast.LayerRef(val),i)


def _option(p, key, args, i):
    return p._finish_node(ast.GeometryOption(key,args),i)


def _drawn(p, loc):
    layers, fields = [], []
    i = p._next_non_newline_index()
    if head(p,i,{"ORIGINAL"}):
        p.pos = i+1
        fields.append(_option(p,"ORIGINAL",[],i))
    else:
        layers = original_layer_list(p,_DRAWN)
    i = p._next_non_newline_index()
    if head(p,i,{"IGNORE"}):
        p.pos = i+1
        ignored = original_layer_list(p,_DRAWN)
        if not ignored:
            p._field_error("EXTENT DRAWN IGNORE requires an original layer",p._next_non_newline_index())
        fields.append(_option(p,"IGNORE",ignored,i))
    i = p._next_non_newline_index()
    if head(p,i,_DRAWN):
        p._field_error("Unexpected or repeated option in EXTENT DRAWN",i)
    return ast.DRCOp("EXTENT DRAWN",layers,[],fields,**loc)


def _cell(p, loc):
    op = "EXTENT CELL"
    names, fields, seen = [], [], set()
    i = p._next_non_newline_index()
    if head(p,i,{"LIST"}):
        p.pos = i+1
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "$" or not _candidate(p,j,_CELL):
            p._field_error(op+" LIST requires a literal cell list name",j)
        fields.append(_option(p,"LIST",[_name(p,j,list_name=True)],i))
    else:
        while _candidate(p,i,_CELL):
            names.append(_name(p,i))
            i = p._next_non_newline_index()
        if not names:
            p._field_error(op+" requires a cell name or LIST",i)
    i = p._next_non_newline_index()
    if p.tokens[i].raw in {"*","/","!"} and i == p.pos:
        p._field_error(op+" wildcard and regex patterns must be quoted",i)
    while key := _key(p,i,_CELL):
        if key in {"LIST","OCCUPIED","MATCH","GOLDEN","PRESERVE"} or key in seen:
            p._field_error("Unexpected or repeated "+key+" in "+op,i)
        seen.add(key)
        p.pos = i+1
        args = []
        if key in _SIZE:
            args.append(argument(p,_CELL,key,"a distance",numeric=True,keep_next=True))
        elif key in {"ORIGINAL","MAPPED"}:
            if p._take_field_token(T.IDENT,"OCCUPIED"):
                key += " OCCUPIED"
        elif key == "WITH":
            phrase(p,("MATCH",),key)
            key = "WITH MATCH"
            if p._take_field_token(T.IDENT,"GOLDEN"):
                key += " GOLDEN"
        elif key == "WINDOW":
            phrase(p,("PRESERVE",),key)
            key = "WINDOW PRESERVE"
        fields.append(_option(p,key,args,i))
        i = p._next_non_newline_index()
    return ast.DRCOp(op,names,[],fields,**loc)


def parse(p, op, loc):
    if op == "EXTENT DRAWN":
        return _drawn(p,loc)
    if op == "EXTENT CELL":
        return _cell(p,loc)
    i = p._next_non_newline_index()
    layers = [_layer(p,i)] if _candidate(p,i,(),signed=True,grouped=True,prefix=True) else []
    return ast.DRCOp(op,layers,[],[],**loc)


def fact_fields(op):
    if op.op != "EXTENT CELL":
        for x in op.operands:
            yield "layer",x
    for f in op.modifiers:
        for x in f.arguments:
            if f.kind == "IGNORE":
                yield "layer",x
            elif f.kind in _SIZE:
                yield "scalar",x


def validate(v, op, scope):
    if op.op == "EXTENT":
        for x in op.operands:
            if isinstance(x,ast.NumberLiteral) or isinstance(x,ast.UnaryOp) and x.op == "+":
                validate_original_operand(v,x,scope,op.op,"semantic.extent.")
            elif isinstance(x,ast.FuncCall) or layer_lookup(v,scope)(x) == "error":
                v.error("semantic.extent.layer_kind","EXTENT requires an original, polygon or edge layer",x)
        return
    if op.op == "EXTENT DRAWN":
        for _,x in fact_fields(op):
            validate_original_operand(v,x,scope,op.op,"semantic.extent_drawn.")
        return
    lookup = scoped_lookup(v.scalar_values,scope,v.symbol_table.guards)
    seen = set()
    match = False
    for f in op.modifiers:
        key = f.kind.split()[0]
        if ((key in {"MAPPED","ORIGINAL"} and seen & {"MAPPED","ORIGINAL"}) or
                (key in {"OVER","UNDER"} and seen & {"OVER","UNDER"}) or
                (key == "WITH" and seen & _SIZE) or (key in _SIZE and "WITH" in seen)):
            v.error("semantic.extent_cell.conflict","Incompatible EXTENT CELL options",f)
        seen.add(key)
        if key in _SIZE:
            x = f.arguments[0]
            value = constant_number(x,lookup=lookup,on_error=v.error)
            if value is not None and value <= 0:
                v.error("semantic.extent_cell.distance","Extent cell distance must be positive",x)
        elif key == "LIST":
            check_exact_list(v,f.arguments[0],scope,"semantic.extent_cell.")
        match |= key == "WITH"
    for x in op.operands:
        if isinstance(x,ast.StringLiteral):
            if not x.value:
                v.error("semantic.extent_cell.name","Expected a nonempty cell name",x)
            elif match and x.value.startswith(("/","!/")):
                v.error("semantic.extent_cell.match_pattern","WITH MATCH does not accept cell name regexes",x)
            elif x.value.startswith(("/","!/")) and (flags := regex_suffix(x.value)) and all(c in "ebim" for c in flags):
                v.error("semantic.extent_cell.regex_flags","EXTENT CELL does not accept regex flags",x)
