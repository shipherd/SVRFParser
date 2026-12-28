"""PEX xACT inline control language and case-sensitive external filename."""

from . import ast
from .exceptions import ParseError
from .pex_probe_file import _boundary
from .rule_groups import closed_string
from .tokens import LiteralBreak, Token, TokenType as T


_SECTIONS = {"EXTRACT_CONTROL", "NETLIST_CONTROL"}
_FIELDS = {"NET:", "MODEL:", "NETLIST:", "NETLIST_FORMAT:", "R_LAYERS_SELECT:", "R_LAYERS_EXCLUDE:",
           "L_LAYERS_SELECT:", "L_LAYERS_EXCLUDE:"}
_MODELS = {"RCCLK", "RCCL", "RCC", "RCLK", "RCL", "RC", "RLK", "RL", "R", "C", "Cg"}
_FORMATS = {"DSPF", "HSPICE", "SPEF", "SPECTRE", "ELDO", "CALIBREVIEW"}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES", "SOURCEBASED"}
_SCOPE = {"TOPLEVEL", "RECURSIVE"}
_NET_OPTIONS = _NAMES | _SCOPE


def _words(p, start, end):
    i = start
    while i < end:
        t = p.tokens[i]
        if t.type == T.NEWLINE:
            i += 1
            continue
        j = i+1
        while j < end and p.tokens[j].type != T.NEWLINE and p.tokens[j-1].end_offset == p.tokens[j].offset:
            j += 1
        raw = p._verbatim_tokens(i,j)
        yield i, raw, j == i+1 and t.type == T.STRING
        i = j


def _check_body(p, start, end):
    def fail_token(t, what):
        raise ParseError("PEX XACT CONTROL "+what, t.line, t.col, t, recovery_end=end,
                         recovery_limit=p._next_non_newline_index(end))

    def fail(i, what):
        fail_token(p.tokens[i], what)

    if p.source_text:
        for i in range(start+1,end):
            prev = p.tokens[i-1]
            base, line, col = (prev.resume if isinstance(prev,LiteralBreak) and prev.resume else
                               (prev.end_offset,prev.end_line,prev.end_col))
            gap = p.source_text[base:p.tokens[i].offset]
            stripped = gap.lstrip(" \t\f\v")
            if stripped.startswith("/*") or stripped.startswith("//") and prev.type != T.NEWLINE:
                pad = len(gap)-len(stripped)
                off, col = base+pad, col+pad
                fail_token(Token(T.SYMBOL,stripped[:2],line,col,line,col+2,off,off+2),
                           "accepts only whole-line // comments")

    def allowed(section, prev, key):
        if section == "EXTRACT_CONTROL":
            if key == "NET:": return prev != "NET:"
            if key == "MODEL:": return prev == "NET:"
            if key.startswith("R_LAYERS_"): return prev == "MODEL:"
            return key.startswith("L_LAYERS_") and (prev == "MODEL:" or prev.startswith("R_LAYERS_"))
        if key == "MODEL:": return not prev or prev == "NET:"
        if key == "NETLIST:": return prev in {"MODEL:", "NETLIST_FORMAT:", "NET:"}
        if key == "NETLIST_FORMAT:": return prev == "NETLIST:"
        return key == "NET:" and prev in {"MODEL:", "NET:", "NETLIST_FORMAT:"}

    def arguments(key, words, i, section):
        if key == "MODEL:":
            if len(words) != 1 or not (words[0][1] in _MODELS or
                    section == "NETLIST_CONTROL" and words[0][1] == "NONE"):
                fail(words[0][0] if words else i, "requires one valid MODEL value")
        elif key == "NETLIST:":
            if len(words) != 1: fail(words[1][0] if len(words)>1 else i, "requires one NETLIST filename")
        elif key in {"NET:", "NETLIST_FORMAT:"}:
            j = 0
            if key == "NETLIST_FORMAT:":
                if not words or words[0][1] not in _FORMATS:
                    fail(words[0][0] if words else i, "requires a valid NETLIST_FORMAT")
                j = 1
            else:
                while j < len(words) and words[j][1] not in _NET_OPTIONS: j += 1
                if not j: fail(i, "requires at least one net name")
            if j < len(words) and words[j][1] in _NAMES and (key != "NET:" or words[j][1] != "SOURCEBASED"): j += 1
            if j < len(words) and words[j][1] in _SCOPE: j += 1
            if j != len(words): fail(words[j][0], "has invalid name or scope options")
        elif key.startswith("R_LAYERS_"):
            j = 0
            while j < len(words) and words[j][1] not in {"VIA", "VIANAME"}: j += 1
            while j < len(words):
                if words[j][1] != "VIA": fail(words[j][0], "requires VIA before VIANAME")
                via = words[j][0]
                j += 1
                for _ in range(2):
                    if j == len(words) or words[j][1] in {"VIA", "VIANAME"}: fail(via, "requires two layers after VIA")
                    j += 1
                if j < len(words) and words[j][1] == "VIANAME":
                    label = words[j][0]
                    j += 1
                    if j == len(words) or words[j][1] in {"VIA", "VIANAME"}: fail(label, "requires a via name")
                    while j < len(words) and words[j][1] not in {"VIA", "VIANAME"}: j += 1
                elif j < len(words) and words[j][1] != "VIA":
                    fail(words[j][0], "requires VIA or VIANAME after a via layer pair")

    rows = list(_words(p,start+1,end-1))
    k = 0
    extract = False
    while k < len(rows):
        at, section, _ = rows[k]
        if section not in _SECTIONS: fail(at, "requires a control section")
        if section == "EXTRACT_CONTROL":
            if extract: fail(at, "repeats EXTRACT_CONTROL")
            extract = True
        k += 1
        if k == len(rows) or rows[k][1] != "{":
            fail(rows[k][0] if k<len(rows) else end-1, "requires a space-delimited {")
        k += 1
        prev, have_target = "", False
        while k < len(rows) and rows[k][1] != "}":
            field, key, _ = rows[k]
            if key not in _FIELDS: fail(field, "requires an uppercase field followed immediately by :")
            if not allowed(section, prev, key): fail(field, "has a misplaced field")
            k += 1
            begin = k
            while k < len(rows) and rows[k][1] not in _FIELDS and rows[k][1] != "}":
                index, word, quoted = rows[k]
                if quoted and not closed_string(word):
                    fail(index, "has an unterminated quoted name")
                if not quoted and (any(c in word for c in '[]{}"') or ":" in word and
                        (word == ":" or word.endswith(":") or word.split(":",1)[0].upper()+":" in _FIELDS)):
                    fail(index, "requires space-delimited fields and quoted special names")
                k += 1
            arguments(key, rows[begin:k], field, section)
            prev = key
            # The reference also shows per-net overrides for an implicit netlist.
            have_target |= key in {"NETLIST_FORMAT:", "NET:"}
        if k == len(rows): fail(end-1, "requires a space-delimited }")
        if (section == "EXTRACT_CONTROL" and prev in {"", "NET:"} or
                section == "NETLIST_CONTROL" and (not have_target or prev == "NETLIST:")):
            fail(rows[k][0], "has an incomplete control section")
        k += 1
    if not rows: fail(end-1, "requires a control section")


def _inline_stop(p, start):
    # Only probe for SVRF statements inside an unclosed program. Control names
    # may otherwise look like directives, and section headers look like rules.
    close = p._segmenter.closing_bracket(start)
    j, braces = start + 1, 0
    while j != close:
        t = p.tokens[j]
        if t.type in {T.EOF, T.PREPROCESSOR}:
            break
        if t.raw == "{":
            braces += 1
        elif t.raw == "}":
            if not braces:
                break
            braces -= 1
        elif close is None and _boundary(p, j, field=True):
            if t.raw not in _SECTIONS or p.tokens[p._next_non_newline_index(j+1)].raw != "{":
                break
        j += 1
    return j


def _issue(p, i, why):
    end = i
    while not _boundary(p, end, field=True):
        if p.tokens[end].raw == "[":
            end = _inline_stop(p, end)
            if p.tokens[end].raw != "]":
                break
            end += 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError("PEX XACT CONTROL " + why, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, head_end):
    start = p._cur()
    p.pos = head_end
    i = p._next_non_newline_index()
    if p._take_field_token(T.IDENT, "FILE"):
        i = p._next_non_newline_index()
        if p.tokens[i].type == T.STRING and not closed_string(p.tokens[i].raw):
            _issue(p, i, "has an unterminated filename")
        path = None if _boundary(p, i, field=True) else p._literal_field(path=True)
        if path is None:
            _issue(p, i, "FILE requires a filename")
        args = ["FILE", p._finish_node(ast.StringLiteral(str(path)), i)]
    elif p.tokens[i].raw == "[":
        j = _inline_stop(p, i)
        if p.tokens[j].raw != "]":
            _issue(p, j, "requires ]")
        j += 1
        p.pos = j
        text = p._verbatim_tokens(i,j)
        _check_body(p,i,j)
        args = [p._finish_node(ast.OperationClause(text), i)]
    else:
        _issue(p, i, "requires FILE or [")
    j = p._next_non_newline_index()
    if not _boundary(p, j):
        _issue(p, j, "accepts only one control source")
    return ast.Directive(["PEX", "XACT", "CONTROL"], args, **p._loc(start))
