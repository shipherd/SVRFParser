"""Independent source fields for simple physical GROUP rows, including literal TVF."""
import re


_FIELD = re.compile(r'"[^"\\\r\n]*"|[A-Za-z0-9_.:?*$+\-]+')
_ROW = re.compile(r'GROUP(?:[ \t]+(?:' + _FIELD.pattern + r')){2,}', re.I | re.ASCII)


def collect(rows, text, line, tokens, end, T):
    if len(line) < 3 or line[0].type != T.IDENT or line[0].value != "GROUP":
        return
    start = line[0].offset
    raw = text[start:line[-1].end_offset]
    if not _ROW.fullmatch(raw):
        return
    j = end
    while tokens[j].type == T.NEWLINE:
        j += 1
    t = tokens[j]
    complete = (t.type in (T.EOF, T.PREPROCESSOR, T.RULE_COMMENT) or t.raw == "}" or
                t.type == T.IDENT and t.value in {"GROUP", "LAYER", "VARIABLE", "INCLUDE"} or
                j+1 < len(tokens) and tokens[j+1].raw in {"=", "{"})
    fields = tuple((s[1:-1] if s.startswith('"') else s.upper(), start+m.start(), start+m.end())
                   for m in _FIELD.finditer(raw, 5) for s in (m[0],))
    rows[start] = ("Group", "group", complete, fields)


def actual(node, native, expected, node_end, spans=None):
    complete, want = expected[2:]
    end = want[-1][2]
    if native:
        values = [node["name"], *node["members"]]
        sites = [spans["name"], *spans["members"]]
        got = [(v, s["start_offset"], s["end_offset"]) for v,s in zip(values,sites,strict=True)]
    else:
        sites = [node.name_site(), *(node.member_site(i) for i in range(len(node.members)))]
        got = [(v, s.start_offset, s.end_offset) for v,s in zip((node.name,*node.members),sites,strict=True)]
    if complete and node_end != end:
        return None
    return ("Group", "group", complete, tuple(x for x in got if complete or x[1] < end))
