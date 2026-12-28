"""Lexical extent only: shared by the deck lexer and textual INCLUDE expansion."""

import re

_GAP = re.compile(r"[ \t\f\r\n]+|//[^\r\n]*|/\*[\s\S]*?\*/")
_QUOTE = r"""(?:"(?:\\[\s\S]|[^"\\\r\n])*"|'(?:\\[\s\S]|[^'\\\r\n])*')"""
_PART = re.compile(_QUOTE + r"|[A-Za-z0-9_.]+\??", re.ASCII)
_WORDS = {w: re.compile(w + r"(?![\w.?])", re.I | re.ASCII)
          for w in ("PEX", "THICKNESS", "EQN", "RONLY", "NETLIST", "POSTPROCESS", "LITHO", "FILE",
                    "EXTRACT", "INCLUDE")}
_SHELL_MARK = re.compile(r"""\\[\s\S]|['"\[\]]""")
_FILE_NAME = re.compile(_QUOTE + r"|[A-Za-z0-9_](?:[A-Za-z0-9_.:$+~?*\\-]|/(?![/*]))*")
_MARK = re.compile(_QUOTE + r"|//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z)|@[^\r\n]*|\[|\]")


def _gap(text, i, end):
    while m := _GAP.match(text, i, end):
        i = m.end()
    return i


def extract_include_offset(text, start, end):
    """Return the keyword offset, even when comments or newlines split the head."""
    i = _gap(text, start + 3, end)
    if extract := _WORDS["EXTRACT"].match(text, i, end):
        i = _gap(text, extract.end(), end)
        if _WORDS["INCLUDE"].match(text, i, end):
            return i
    return None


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
    return _balanced_span(text, i, end)


def postprocess_span(text, start, end):
    """Find a complete bracketed shell command, not SVRF comments or expressions."""
    i = start
    for word in ("PEX", "NETLIST", "POSTPROCESS"):
        if not (match := _WORDS[word].match(text, i, end)):
            return None
        i = _gap(text, match.end(), end)
    if i == end or text[i] != "[":
        return None
    quote, depth = None, 1
    for match in _SHELL_MARK.finditer(text, i + 1, end):
        ch = match[0]
        if quote:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if not depth:
                return i, match.end()
    return None


def litho_body_span(text, start, end):
    """Keep the technology-file language out of both SVRF scanners."""
    if not (head := _WORDS["LITHO"].match(text, start, end)):
        return None
    if not (file := _WORDS["FILE"].match(text, _gap(text, head.end(), end), end)):
        return None
    i = _gap(text, file.end(), end)
    if name := _FILE_NAME.match(text, i, end):
        i = _gap(text, name.end(), end)
    return _balanced_span(text, i, end) if i < end and text[i] == "[" else None


def _balanced_span(text, i, end):
    depth = 1
    for m in _MARK.finditer(text, i+1, end):
        if m[0] == "[":
            depth += 1
        elif m[0] == "]":
            depth -= 1
            if not depth:
                return i, m.end()
    return i, None
