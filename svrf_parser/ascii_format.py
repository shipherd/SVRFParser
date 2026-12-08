"""Lexical boundaries of literal DFM RDB ASCII templates, shared with INCLUDE."""

import re


_TRIVIA = re.compile(r"[ \t\f\r\n]+|//[^\r\n]*|/\*[\s\S]*?\*/")
_WORD = {w: re.compile(w + r"(?![A-Za-z0-9_.?])", re.I | re.ASCII) for w in ("RDB", "ASCII", "FORMAT", "SPECS")}
_CLOSE = re.compile(r"[\r\n][ \t\f]*\]")
_EOL = re.compile(r"[\r\n]")


def _skip(text, i, end):
    while trivia := _TRIVIA.match(text, i, end):
        i = trivia.end()
    return i


def _follows(text, i, end, first, second):
    word = _WORD[first].match(text, _skip(text, i, end), end)
    return word and _WORD[second].match(text, _skip(text, word.end(), end), end)


def ascii_marker(text, word, start, end, depth):
    if word == "DFM" and _follows(text, start+3, end, "RDB", "ASCII"):
        return 1, None
    if depth:
        if word == "{":
            return depth + 1, None
        if word == "}":
            return depth - 1, None
        if word == "END" and _follows(text, start+3, end, "FORMAT", "SPECS"):
            return 0, None
        if word == "FORMAT":
            opening = _skip(text, start+6, end)
            if opening < end and text[opening] == "[":
                closing = _CLOSE.search(text, opening+1, end)
                return depth, (opening, closing.end() if closing else None)
    return depth, None


def valid_opening_line(raw):
    newline = _EOL.search(raw, 1)
    return newline is not None and _skip(raw, 1, newline.start()) == newline.start()
