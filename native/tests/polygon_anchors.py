"""Independent source fields for complete one-layer polygon selections."""
import re
from selection_fields import fields

OPS = {s: "polygon_"+s.lower().replace(" ", "_") for s in ("AREA","NOT AREA","DONUT","NOT DONUT","HOLES","VERTEX","PERIMETER")}
TAGS = tuple(OPS.values())
PROTECTED = re.compile(r"\b(?:AREA|DONUT|HOLES|VERTEX|PERIM(?:ETER)?)\b", re.I | re.ASCII)
_PRIMARY = {"AREA","DONUT","HOLES","VERTEX","PERIMETER"}
_NOT_LAYER = _PRIMARY | {"NOT","NET","WITH","CRITICAL","DFM","INNER","EMPTY","SINGULAR","ALSO","PRECISE"}
_CMP = {"<",">","<=",">=","==","!="}


def actual(n):
    return fields(n, OPS)


def collect(out, row, tokens, end, T):
    if len(row)<2 or not any(t.type == T.IDENT and t.value in _PRIMARY for t in row):
        return
    def word(i):
        return row[i].value if (i<len(row) and row[i].type==T.IDENT and
                                 (i+1==len(row) or row[i+1].raw not in {":","::"})) else None
    def atom(i):
        if i>=len(row):
            return None, i
        t = row[i]
        if t.type not in {T.IDENT,T.STRING,T.NUMBER}:
            return None, i
        j = i+1
        while j+1<len(row) and row[j].raw in {":","::"} and row[j+1].type in {T.IDENT,T.NUMBER}:
            j += 2
        if j>i+1 or t.type==T.IDENT:
            kind, value = "LayerRef", "".join(q.raw for q in row[i:j]).upper()
        else:
            kind, value = ("NumberLiteral" if t.type==T.NUMBER else "StringLiteral"), t.value
        return (kind, value, t.offset, row[j-1].end_offset), j
    assigned = row[0].type==T.IDENT and row[1].raw=="="
    i = start = 2 if assigned else 0
    op, source, cs, opts = None, None, [], []
    while i<len(row):
        t, k = row[i], word(i)
        if t.raw in _CMP:
            v,j = atom(i+1)
            if not v or v[0]=="StringLiteral" or word(i+1) in _NOT_LAYER:
                return
            cs.append(("Constraint", t.raw, (v,), t.offset, v[-1]))
            i = j
        elif k in _PRIMARY or k=="NOT":
            if op is not None:
                return
            if k=="NOT":
                if word(i+1) not in {"AREA","DONUT"}:
                    return
                i += 1
                k = "NOT "+word(i)
            op, i = k, i+1
        elif k in {"INNER","EMPTY","SINGULAR"}:
            name, children = k, ()
            i += 1
            if name=="SINGULAR":
                if word(i)!="ALSO":
                    return
                name, i = "SINGULAR ALSO",i+1
                if word(i)=="PRECISE":
                    children = (("GeometryOption","PRECISE",(),row[i].offset,row[i].end_offset),)
                    i += 1
            opts.append(("GeometryOption",name,children,t.offset,row[i-1].end_offset))
        else:
            if source is not None or k in _NOT_LAYER:
                return
            source, i = atom(i)
            if source is None:
                return
    if op is None or source is None or len(cs)>2 or (op in {"AREA","NOT AREA","VERTEX","PERIMETER"} and not cs):
        return
    if opts and op!="HOLES":
        return
    while tokens[end].type==T.NEWLINE:
        end += 1
    if not (tokens[end].type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or tokens[end].raw=="}" or
            end+1<len(tokens) and tokens[end+1].raw in {"=","{"}):
        return
    stop = row[-1].end_offset
    out[row[0].offset] = ("LayerAssignment" if assigned else "DRCOp", OPS[op], row[0].raw.upper() if assigned else None,
                          row[start].offset, stop, (source,),tuple(cs),tuple(opts),stop)
