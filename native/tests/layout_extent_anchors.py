"""Independent expected trees for layout extent rows and original-layout checks."""
import re
from geometry_anchor_tree import actual

PROTECTED = re.compile(r'^[ \t]*(?:["\w.:]+[ \t]*=[ \t]*(?:\([ \t]*)?)?EXTENT\b',re.I|re.M|re.ASCII)
TAGS = {"extent_default","extent_single","extent_boolean","extent_nested_drawn","extent_drawn","extent_cell_union"}
DRAWN = {"ACUTE", "ANGLED", "OFFGRID", "SKEW"}
DRAWN_PAYLOAD = re.compile(r"\bDRAWN[ \t]+(?:ACUTE|ANGLED|OFFGRID|SKEW)\b", re.I | re.ASCII)
TAGS.update("drawn_" + word.lower() for word in DRAWN)


def _leaf(t,T):
    if t.type == T.IDENT:
        return "LayerRef",t.value,t.offset,t.end_offset
    if t.type == T.STRING:
        return "StringLiteral",t.value,t.offset,t.end_offset
    if t.type == T.NUMBER:
        return "NumberLiteral",t.value,t.offset,t.end_offset


def _drawn(rest, start, stop, T):
    args, fields = [], []
    j = 0
    if rest and rest[0].value == "ORIGINAL":
        fields.append(("ORIGINAL",rest[0].offset,rest[0].end_offset,()))
        j = 1
    else:
        while j<len(rest) and rest[j].value != "IGNORE":
            val = _leaf(rest[j],T)
            if val is None or rest[j].value in {"ORIGINAL","AND","OR","NOT"}:
                return
            args.append(val)
            j += 1
    if j<len(rest):
        if rest[j].value!="IGNORE" or j+1==len(rest):
            return
        ignored = tuple(_leaf(t,T) for t in rest[j+1:])
        if None in ignored or any(t.value in {"ORIGINAL","IGNORE","AND","OR","NOT"} for t in rest[j+1:]):
            return
        fields.append(("IGNORE",rest[j].offset,rest[-1].end_offset,ignored))
    return "EXTENT DRAWN",start,stop,tuple(args),tuple(fields)


def collect_drawn(out, row, tokens, end, T):
    n = len(row)
    if n in {2, 3} and row[0].value == "DRAWN":
        if n == 3 and row[2].raw != "}":
            return
        if n == 2:
            while end < len(tokens) and tokens[end].type == T.NEWLINE:
                end += 1
            if end >= len(tokens) or tokens[end].raw != "}":
                return
        a, b = 0, 1
    elif n in {4, 5} and row[0].type == T.IDENT and row[2].value == "DRAWN":
        if not (n == 4 and row[1].raw == "=" or n == 5 and row[1].raw == "{" and row[4].raw == "}"):
            return
        a, b = 2, 3
    elif (n == 9 and row[0].type == T.IDENT and row[1].raw == "=" and
          [t.raw.upper() for t in row[2:6]] == ["DFM", "COPY", "(", "DRAWN"] and
          row[7].raw == ")" and row[8].raw.upper() == "EDGE"):
        a, b = 5, 6
    else:
        return
    word = row[b].raw.upper()
    if row[a].type != T.IDENT or row[b].type != T.IDENT or word not in DRAWN:
        return
    start, stop = (row[4].offset, row[7].end_offset) if n == 9 else (row[a].offset, row[b].end_offset)
    out[start] = "DRCOp", "drawn_" + word.lower(), ("DRAWN " + word, start, stop, (), ())


def collect(out, row, tokens, end, T):
    collect_drawn(out, row, tokens, end, T)
    if (len(row)==9 and row[0].type==T.IDENT and [t.value for t in row[1:5]]==["=","(","EXTENT","CELL"]
            and row[5].type in (T.IDENT,T.STRING) and (row[6].raw,row[7].value)==(")","OR")
            and all(row[i].type==T.IDENT for i in (3,4,7,8))):
        # Without a following boundary, OR may only be part of a multiline expression.
        j=end
        while j<len(tokens) and tokens[j].type==T.NEWLINE:
            j+=1
        if not (j==len(tokens) or tokens[j].type in (T.EOF,T.PREPROCESSOR,T.RULE_COMMENT) or tokens[j].raw=="}"
                or j+1<len(tokens) and tokens[j+1].raw in {"=","{"}):
            return
        t=row[5]
        name=("LayerRef",t.raw,t.offset,t.end_offset) if t.type==T.IDENT else _leaf(t,T)
        a,b=row[2].offset,row[8].end_offset
        cell=("EXTENT CELL",a,row[6].end_offset,(name,),())
        expr=("OR",a,b,cell,_leaf(row[8],T))
        out[row[0].offset]="LayerAssignment","extent_cell_union",(row[0].value,row[0].offset,b,expr)
        return
    idx = 2 if len(row)>2 and row[1].raw=="=" else 0
    if len(row)<=idx or row[idx].type!=T.IDENT or row[idx].value!="EXTENT":
        return
    j=end
    while j<len(tokens) and tokens[j].type==T.NEWLINE:
        j+=1
    # A row continuing a list or an optional operand is not a complete witness.
    if j<len(tokens) and ((tokens[j].type==T.IDENT and tokens[j].value in {"IGNORE","ORIGINAL","DRAWN","CELL"})
                          or tokens[j].type in (T.IDENT,T.NUMBER,T.STRING) and
                          j+1<len(tokens) and tokens[j+1].type==T.NEWLINE and tokens[j].value!="EXTENT"):
        return
    start, stop = row[idx].offset,row[-1].end_offset
    rest = row[idx+1:]
    fields, args = (), ()
    if rest and rest[0].value=="DRAWN":
        tree=_drawn(rest[1:],start,stop,T)
        if tree is not None:
            out[start]="DRCOp","extent_drawn",tree
        return
    if not rest:
        tag="extent_default"
    elif len(rest)==1 and (v:=_leaf(rest[0],T)) is not None and rest[0].value!="CELL":
        tag,args="extent_single",(v,)
    elif len(rest)==5 and rest[0].raw=="(" and rest[2].value=="OR" and rest[4].raw==")":
        l,r=_leaf(rest[1],T),_leaf(rest[3],T)
        if not l or not r:
            return
        tag,args="extent_boolean",(("OR",rest[0].offset,rest[4].end_offset,l,r),)
    elif len(rest)>=4 and rest[0].raw=="(" and rest[-1].raw==")" and (rest[1].value,rest[2].value)==("EXTENT","DRAWN"):
        nested=_drawn(rest[3:-1],rest[0].offset,rest[-1].end_offset,T)
        if nested is None:
            return
        tag,args="extent_nested_drawn",(nested,)
    else:
        return
    out[start]="DRCOp",tag,("EXTENT",start,stop,args,fields)
