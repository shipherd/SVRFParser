"""Read complete unambiguous neighbor rows directly from tokens, not from a parser."""
import re
from selection_fields import fields

TAGS = ("neighbor_positive", "neighbor_negative")
PROTECTED = re.compile(r"\bWITH[ \t]+NEIGHBOR\b", re.I | re.ASCII)
CMPS = {"<", "<=", ">", ">=", "==", "!="}
FLAGS = {"SQUARE", "CONNECTED"}


def collect(out, row, tokens, end, T):
    if len(row) < 8 or not any(t.value == "NEIGHBOR" for t in row[:8]):
        return
    assigned = row[1].raw == "=" and row[0].type == T.IDENT
    start = 2 if assigned else 0
    nv = len(row)
    def word(i):
        return row[i].value if i < nv and row[i].type == T.IDENT else None
    def leaf(i):
        if i >= nv:
            return None
        t = row[i]
        if t.type == T.IDENT:
            return "LayerRef", t.raw.upper(), t.offset, t.end_offset
        if t.type in {T.STRING, T.NUMBER}:
            return ("StringLiteral" if t.type == T.STRING else "NumberLiteral"), t.value, t.offset, t.end_offset
    def bounds(i):
        bs = []
        while i+1 < nv and row[i].raw in CMPS:
            v = leaf(i+1)
            if v is None or v[0] == "StringLiteral":
                break
            bs.append(("Constraint", row[i].raw, (v,), row[i].offset, v[-1]))
            i += 2
        return tuple(bs), i
    i, layers = start, []
    while i < nv and word(i) not in {"WITH", "NOT"} and len(layers) < 2:
        v = leaf(i)
        if not v:
            return
        layers.append(v)
        i += 1
    neg = word(i) == "NOT"
    i += neg
    if word(i) != "WITH" or word(i+1) != "NEIGHBOR":
        return
    i += 2
    while i < nv and row[i].raw not in CMPS and len(layers) < 2:
        if i+4 < nv and row[i].raw == "(" and word(i+1) == "OR" and row[i+4].raw == ")" and leaf(i+2) and leaf(i+3):
            layers.append(("BinaryOp", "OR", (leaf(i+2),leaf(i+3)), row[i].offset, row[i+4].end_offset))
            i += 5
        elif (v := leaf(i)):
            layers.append(v)
            i += 1
        else:
            return
    count, i = bounds(i)
    if not layers or not 1 <= len(count) <= 2 or word(i) != "SPACE":
        return
    s = i
    distance, i = bounds(i+1)
    if not 1 <= len(distance) <= 2:
        return
    def option(k, a, b, args=()):
        return "GeometryOption", k, args, row[a].offset, row[b-1].end_offset
    fields = [option("SPACE", s, i, distance)]
    while i < nv:
        k, s, args = word(i), i, ()
        i += 1
        if k == "NOT" and word(i) == "CONNECTED":
            k = "NOT CONNECTED"
            i += 1
        elif k == "INSIDE" and (word(i),word(i+1)) == ("OF","LAYER") and leaf(i+2):
            args, k, i = (leaf(i+2),), "INSIDE OF LAYER", i+3
        elif k == "CENTERS":
            if word(i) in {"REGION", "TIE"}:
                args, i = (option(word(i),i,i+1),), i+1
            if word(i) in {"OCTAGONAL", "ORTHOGONAL"} and word(i+1) == "ONLY":
                args += (option(word(i)+" ONLY",i,i+2),)
                i += 2
        elif k not in FLAGS:
            return
        fields.append(option(k,s,i,args))
    while tokens[end].type == T.NEWLINE:
        end += 1
    if not (tokens[end].type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or tokens[end].raw == "}" or
            end+1 < len(tokens) and tokens[end+1].raw in {"=", "{"}):
        return
    tag = "LayerAssignment" if assigned else "DRCOp"
    stop = row[-1].end_offset
    out[row[0].offset] = (tag, TAGS[neg], row[0].raw.upper() if assigned else None, row[start].offset,
                          stop, tuple(layers), count, tuple(fields), stop)


def actual(n):
    return fields(n, {"WITH NEIGHBOR": TAGS[0], "NOT WITH NEIGHBOR": TAGS[1]})
