"""Compare complete postfix width assignments against their original token fields."""
import re

TAGS = ("width_positive", "width_negative")
PROTECTED = re.compile(r"\bWITH[ \t]+WIDTH\b", re.I | re.ASCII)
_CMPS = {"<", "<=", ">", ">=", "==", "!="}


def _token(t, T):
    if t.type == T.IDENT:
        return "LayerRef", t.raw.upper(), t.offset, t.end_offset
    if t.type == T.NUMBER:
        return "NumberLiteral", t.value, t.offset, t.end_offset
    if t.type == T.STRING:
        return "StringLiteral", t.value, t.offset, t.end_offset


def collect(out, row, tokens, end, T):
    if not 7 <= len(row) <= 10 or row[0].type != T.IDENT or row[1].raw != "=":
        return
    negative = row[3].type == T.IDENT and row[3].value == "NOT"
    i = 3 + negative
    if (row[i].value != "WITH" or row[i+1].value != "WIDTH" or
            row[i].type != T.IDENT or row[i+1].type != T.IDENT):
        return
    while tokens[end].type == T.NEWLINE:
        end += 1
    if not (tokens[end].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or tokens[end].raw == "}"
            or end+1 < len(tokens) and tokens[end+1].raw in {"=", "{"}):
        return
    layer = _token(row[2], T)
    bounds = []
    i += 2
    while i+1 < len(row) and row[i].raw in _CMPS:
        v = _token(row[i+1], T)
        if not v or v[0] == "StringLiteral":
            return
        bounds.append((row[i].raw, v, row[i].offset, v[-1]))
        i += 2
    if layer and i == len(row) and 1 <= len(bounds) <= 2:
        stop = row[-1].end_offset
        out[row[0].offset] = ("LayerAssignment", TAGS[negative], row[0].raw.upper(), row[2].offset,
                              stop, layer, tuple(bounds), stop)


def actual(n):
    def span(x):
        s = x.get("span", x)
        return s.get("start_offset"), s.get("end_offset")
    def leaf(x):
        return (x.get("type"), x.get("name", x.get("value")), *span(x)) if isinstance(x, dict) else None
    op = n.get("expression", {})
    if (op.get("type") != "DRCOp" or op.get("op") not in {"WITH WIDTH", "NOT WITH WIDTH"}
            or len(op["operands"]) != 1 or not 1 <= len(op["constraints"]) <= 2 or op["modifiers"]):
        return None
    cs = op["constraints"]
    if not all(isinstance(c, dict) and c.get("type") == "Constraint" for c in cs):
        return None
    bounds = tuple((c["op"], leaf(c["value"]), *span(c)) for c in cs)
    return ("LayerAssignment", TAGS[op["op"] == "NOT WITH WIDTH"], n["name"], *span(op),
            leaf(op["operands"][0]), bounds, span(n)[1])
