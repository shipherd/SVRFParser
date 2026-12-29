"""Source checks for complete directional assignments with simple fields or a parenthesized input operation."""

import re

OPS = {"GROW", "SHRINK"}
DIRECTIONS = {"BOTTOM", "LEFT", "RIGHT", "TOP"}
PROTECTED = re.compile(r"^[ \t]*[\w.:]+[ \t]*=[ \t]*\([ \t]*(?:GROW|SHRINK)\b", re.I | re.M | re.ASCII)


def _leaf(tokens, i, T, *, scalar):
    a = tokens[i]
    sign = None
    if scalar and a.raw in {"+", "-"}:
        sign = a.raw
        i += 1
        if i >= len(tokens):
            return None, i
    t = tokens[i]
    if t.type == T.NUMBER:
        value = ("NumberLiteral", -t.value if sign == "-" else t.value)
    elif t.type == T.IDENT and not sign and t.raw.upper() not in OPS | DIRECTIONS | {"BY", "SEQUENTIAL"}:
        value = ("LayerRef", t.raw.upper())
    elif t.type == T.STRING and not sign:
        value = ("StringLiteral", t.value)
    else:
        return None, i
    if sign == "+":
        value = ("UnaryOp", "+", (*value, t.offset, t.end_offset))
    return (*value, a.offset, t.end_offset), i+1


def _operation(ts, T, layer=None, start=None):
    if not ts or ts[0].raw.upper() not in OPS:
        return None
    op = ts[0].raw.upper()
    i, fields, count = 1, [], 0
    while i < len(ts):
        word = ts[i].raw.upper()
        if word in DIRECTIONS and i+2 < len(ts) and ts[i+1].raw.upper() == "BY":
            value, i = _leaf(ts, i+2, T, scalar=True)
            if value is None:
                return None
            fields.extend((word, ("BY", value)))
            count += 1
        elif op == "GROW" and word == "SEQUENTIAL" and word not in fields:
            fields.append(word)
            i += 1
        elif layer is None:
            layer, i = _leaf(ts, i, T, scalar=False)
            if layer is None:
                return None
        else:
            return None
    if layer is not None and count:
        return "DRCOp", op, layer, tuple(fields), ts[0].offset if start is None else start, ts[-1].end_offset
    return None


def collect(out, row, tokens, end, T):
    if len(row) < 5 or row[0].type != T.IDENT or row[1].raw != "=":
        return
    parts = row[2:]
    j = end
    while tokens[j].type == T.NEWLINE:
        j += 1
    if parts[0].raw == "(" and parts[1].raw.upper() in OPS:
        close = next((i for i in range(2, len(parts)) if parts[i].raw == ")"), None)
        if close is None:
            return
        inner = _operation(parts[1:close], T)
        if not inner:
            return
        inner = (*inner[:-2], parts[0].offset, parts[close].end_offset)
        tail = parts[close+1:]
        if not tail and tokens[j].raw.upper() in OPS:
            begin = j
            while tokens[j].type not in {T.NEWLINE, T.EOF}:
                j += 1
            tail = tokens[begin:j]
            while tokens[j].type == T.NEWLINE:
                j += 1
        expr = _operation(tail, T, inner, parts[0].offset)
        tag = "directional_chain"
    elif parts[0].raw.upper() in OPS:
        expr = _operation(parts, T)
        tag = "directional_size"
    else:
        return
    if expr and (tokens[j].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or tokens[j].raw == "}"
                 or j+1 < len(tokens) and tokens[j+1].raw in {"=", "{"}):
        out[row[0].offset] = "LayerAssignment", tag, row[0].raw.upper(), expr, expr[-1]


def _actual(n):
    k, site = n["type"], n.get("span", n)
    if k == "DRCOp" and len(n["operands"]) == 1 and not n["constraints"]:
        fields = tuple((m[0], _actual(m[1])) if isinstance(m, (tuple, list)) else m for m in n["modifiers"])
        val = k, n["op"], _actual(n["operands"][0]), fields
    elif k == "UnaryOp":
        val = k, n["op"], _actual(n["operand"])
    elif k in {"LayerRef", "StringLiteral", "NumberLiteral"}:
        val = k, n.get("name", n.get("value"))
    else:
        return None
    return (*val, site["start_offset"], site["end_offset"])


def actual(n, tag):
    return "LayerAssignment", tag, n["name"], _actual(n["expression"]), n.get("span", n)["end_offset"]
