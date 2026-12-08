"""Lexical extent only: shared by the deck lexer and textual INCLUDE expansion."""

import re

_GAP = re.compile(r"[ \t\f\r\n]+|//[^\r\n]*|/\*[\s\S]*?\*/")
_QUOTE = r"""(?:"(?:\\[\s\S]|[^"\\\r\n])*"|'(?:\\[\s\S]|[^'\\\r\n])*')"""
_PART = re.compile(_QUOTE + r"|[A-Za-z0-9_.]+\??", re.ASCII)
_WORDS = {w: re.compile(w + r"(?![\w.?])", re.I | re.ASCII) for w in ("PEX", "THICKNESS", "EQN", "RONLY")}
_MARK = re.compile(_QUOTE + r"|//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z)|@[^\r\n]*|\[|\]")


def _gap(text, i, end):
    while m := _GAP.match(text, i, end):
        i = m.end()
    return i


def thickness_opening(text, start, end):
    def word(i, w):
        return _WORDS[w].match(text, _gap(text, i, end), end)
    if not (p := _WORDS["PEX"].match(text, start, end)) or not (t := word(p.end(), "THICKNESS")):
        return None
    i = _gap(text, t.end(), end)
    while part := _PART.match(text, i, end):
        i = _gap(text, part.end(), end)
        if i == end or text[i] != ":":
            break
        i = _gap(text, i + (2 if text.startswith("::", i) else 1), end)
    else:
        return None
    if not (eq := word(i, "EQN")):
        return None
    mode = word(eq.end(), "RONLY")
    i = _gap(text, (mode or eq).end(), end)
    return i if i < end and text[i] == "[" else None


def thickness_span(text, start, end):
    i = thickness_opening(text, start, end)
    if i is None:
        return None
    depth = 1
    for m in _MARK.finditer(text, i+1, end):
        if m[0] == "[":
            depth += 1
        elif m[0] == "]":
            depth -= 1
            if not depth:
                return i, m.end()
    return i, None
