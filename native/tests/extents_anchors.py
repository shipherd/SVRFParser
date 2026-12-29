"""Read expected fields and character offsets from complete prefix EXTENTS assignments."""
import re

TAGS = {"": "extents_plain", "SQUARES": "extents_squares", "CENTERS": "extents_centers",
        "INSIDE OF LAYER": "extents_restricted"}
EXPANDED = "extents_expanded_squares"
ALL_TAGS = (*TAGS.values(), EXPANDED)
PROTECTED = re.compile(r"^[ \t]*[\w.:]+[ \t]*=[ \t]*EXTENTS\b", re.I | re.M | re.ASCII)
_RESERVED = {("LayerRef", k) for k in ("EXTENTS", "CENTERS", "SQUARES", "INSIDE")}


def _token(t, T):
    if t.type == T.IDENT:
        return ("LayerRef", t.raw.upper(), t.offset, t.end_offset)
    if t.type == T.NUMBER:
        return ("NumberLiteral", t.value, t.offset, t.end_offset)
    if t.type == T.STRING:
        return ("StringLiteral", t.value, t.offset, t.end_offset)
    return None


def collect(out, row, tokens, end, T):
    if (not (4 <= len(row) <= 8 or len(row) == 11) or row[0].type != T.IDENT or row[1].raw != "="
            or row[2].type != T.IDENT or row[2].value != "EXTENTS"):
        return
    j = end
    while tokens[j].type == T.NEWLINE:
        j += 1
    if not (tokens[j].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or tokens[j].raw == "}"
            or j+1 < len(tokens) and tokens[j+1].raw in {"=", "{"}):
        return
    if len(row) == 11:
        if (row[3].raw != "(" or [row[i].raw.upper() for i in (4,5,7,9,10)] != ["EXPAND","EDGE","BY",")","SQUARES"]):
            return
        edge, distance = _token(row[6], T), _token(row[8], T)
        if edge is None or distance is None:
            return
        layer = ("EXPAND EDGE", edge, distance, row[3].offset, row[9].end_offset)
        field = "SQUARES", (), row[10].offset, row[10].end_offset
        out[row[0].offset] = ("LayerAssignment", EXPANDED, row[0].raw.upper(), row[2].offset,
                              row[10].end_offset, layer, field, row[10].end_offset)
        return
    layer = _token(row[3], T)
    if layer is None or layer[:2] in _RESERVED:
        return
    words = tuple(t.value if t.type == T.IDENT else None for t in row[4:])
    mode, args = "", ()
    if words == ("SQUARES",):
        mode = "SQUARES"
    elif words[:1] == ("CENTERS",) and len(words) <= 2:
        mode = "CENTERS"
        if len(words) == 2:
            args = (_token(row[-1], T),)
    elif words[:3] == ("INSIDE", "OF", "LAYER") and len(words) == 4:
        mode, args = "INSIDE OF LAYER", (_token(row[-1], T),)
    elif words:
        return
    if None in args or any(a[:2] in _RESERVED for a in args):
        return
    stop = row[-1].end_offset
    field = (mode, args, row[4].offset, stop) if mode else None
    out[row[0].offset] = ("LayerAssignment", TAGS[mode], row[0].raw.upper(), row[2].offset, stop, layer, field, stop)


def actual(n):
    def scalar(v):
        if not isinstance(v, dict):
            return None
        site = v.get("span", v)
        return v.get("type"), v.get("name", v.get("value")), site.get("start_offset"), site.get("end_offset")
    op = n.get("expression", {})
    if op.get("op") != "EXTENTS" or len(op["operands"]) != 1 or op["constraints"] or len(op["modifiers"]) > 1:
        return None
    site = op.get("span", op)
    mode, field = "", None
    if op["modifiers"]:
        f, = op["modifiers"]
        if not isinstance(f, dict) or f.get("type") != "GeometryOption" or f.get("kind") not in TAGS:
            return None
        fs = f.get("span", f)
        mode = f["kind"]
        field = mode, tuple(scalar(v) for v in f["arguments"]), fs["start_offset"], fs["end_offset"]
    inp, = op["operands"]
    if not isinstance(inp, dict):
        return None
    tag = TAGS[mode]
    if inp.get("op") == "EXPAND EDGE" and mode == "SQUARES":
        if (len(inp["operands"]) != 1 or inp["constraints"] or len(inp["modifiers"]) != 1
                or not isinstance(inp["modifiers"][0], (list, tuple)) or len(inp["modifiers"][0]) != 2
                or inp["modifiers"][0][0] != "BY"):
            return None
        span = inp.get("span", inp)
        value = "EXPAND EDGE", scalar(inp["operands"][0]), scalar(inp["modifiers"][0][1]), span["start_offset"], span["end_offset"]
        tag = EXPANDED
    else:
        value = scalar(inp)
    return ("LayerAssignment", tag, n["name"], site["start_offset"], site["end_offset"],
            value, field, n.get("span", n)["end_offset"])
