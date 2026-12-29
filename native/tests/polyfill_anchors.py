"""Independent numeric POLYFILL coordinate values and physical token ranges."""
import re
from decimal import Decimal


_NUMBER = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z", re.ASCII)
_BOUNDARIES = {"DFM", "OUTPUT", "STEP", "OFFSET", "SPACE", "SPACEX", "SPACEY", "SPACEXY", "DISPLACE",
               "ROTATION", "FLIPX", "ALIGN", "ALLOW", "REPEAT", "AUTOROTATE", "RDB", "RESTRICT", "OPTIMIZABLE"}


def collect(rows, text, line, tokens, end, T):
    if not line or line[0].type != T.IDENT or line[0].value != "POLYFILL":
        return
    j = end-len(line)+1
    def skip(j):
        while j < len(tokens) and tokens[j].type == T.NEWLINE:
            j += 1
        return j
    points = []
    while (j := skip(j)) < len(tokens):
        start = tokens[j].offset
        grouped = tokens[j].raw == "("
        k = skip(j+1) if grouped else j
        sign = ""
        if grouped and k < len(tokens) and tokens[k].raw in {"+", "-"}:
            sign = tokens[k].raw
            k = skip(k+1)
        if k >= len(tokens) or tokens[k].type != T.NUMBER: break
        raw = text[tokens[k].offset:tokens[k].end_offset]
        if not _NUMBER.fullmatch(raw): return
        value = Decimal(sign+raw)
        if grouped:
            k = skip(k+1)
            if k >= len(tokens) or tokens[k].raw != ")": return
        points.append((value, start, tokens[k].end_offset))
        j = k+1
    if len(points)<6 or len(points)%2 or j>=len(tokens): return
    t = tokens[j]
    if (t.type in {T.EOF,T.PREPROCESSOR,T.RULE_COMMENT} or t.raw == "}" or
            t.type == T.IDENT and (t.value in _BOUNDARIES or j+1<len(tokens) and tokens[j+1].raw in {"=", "{"})):
        rows[line[0].offset] = ("DfmClause", "polyfill", points[-1][2], tuple(points))


def actual(node, native, node_end):
    keys, args = (node["keywords"], node["arguments"]) if native else (node.keywords, node.arguments)
    if keys != ["POLYFILL"]: return None
    points = []
    for arg in args:
        if native:
            if arg["type"] != "NumberLiteral": return None
            v, s = arg["value"], arg["span"]
            points.append((Decimal(str(v)),s["start_offset"],s["end_offset"]))
        else:
            if type(arg).__name__ != "NumberLiteral": return None
            points.append((Decimal(str(arg.value)),arg.start_offset,arg.end_offset))
    return ("DfmClause", "polyfill", node_end, tuple(points))
