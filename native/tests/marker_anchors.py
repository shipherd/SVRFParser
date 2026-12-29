"""Independent source expectation for a complete wildcard marker with a scaled size."""
import re


PROTECTED = re.compile(r"\bEXPAND[ \t]+TEXT[ \t]+\?", re.I)


def collect(out, row, tokens, end, T):
    if len(row) == 10 and row[0].type == T.IDENT and row[1].raw == "=":
        row = row[2:]
    if len(row) != 8 or (row[0].value, row[1].value) != ("EXPAND", "TEXT"):
        return
    op, _, pattern, layer, by, number, product, factor = row
    if not (pattern.raw == "?" and layer.type == T.IDENT and by.value == "BY" and
            number.type == T.NUMBER and product.raw == "*" and factor.type == T.IDENT):
        return
    while end < len(tokens) and tokens[end].type == T.NEWLINE:
        end += 1
    if end < len(tokens) and tokens[end].value in {"PRIMARY","CASE","+","-","*","/","^","%"}:
        return
    def site(t, kind):
        return kind, t.value, t.offset, t.end_offset
    out[op.offset] = ("DRCOp","text_marker",op.offset,factor.end_offset,site(pattern,"StringLiteral"),
                      site(layer,"LayerRef"),number.offset,factor.end_offset,site(number,"NumberLiteral"),
                      site(factor,"LayerRef"))


def actual(op):
    def span(v):
        s = v.get("span",v)
        return s["start_offset"],s["end_offset"]
    def site(v):
        return v["type"],v.get("name",v.get("value")),*span(v)
    args, fs = op["operands"], op["modifiers"]
    if op["op"] != "EXPAND TEXT" or op["constraints"] or len(args) != 2 or len(fs) != 1:
        return None
    if not isinstance(fs[0],(list,tuple)) or len(fs[0]) != 2 or fs[0][0] != "BY":
        return None
    v = fs[0][1]
    if v.get("type") != "BinaryOp" or v["op"] != "*":
        return None
    return ("DRCOp","text_marker",*span(op),site(args[0]),site(args[1]),*span(v),site(v["left"]),site(v["right"]))
