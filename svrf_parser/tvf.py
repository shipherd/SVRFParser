"""Static prefix of a TVF script. Never evaluate or search through Tcl commands."""

import re
from bisect import bisect_right
from functools import cached_property


_HEADER = re.compile(r"#!tvf(?=[ \t\r\n]|\Z)", re.I | re.ASCII)
_VERBATIM = re.compile(r"(?:::)?tvf::VERBATIM[ \t]+\{")
_SPECIAL = re.compile(r"[{}\\]")
_COMMENT = re.compile(r"#[^\r\n]*")
_TRIVIA = re.compile(r"[ \t\r\n;]+")


def is_tvf_script(text):
    return _HEADER.match(text) is not None


def opaque_tcl_message(text, start):
    """Describe only the rejected command head, never inspect subsequent commands."""
    message = "Remaining TVF commands require Tcl evaluation"
    if text[start] == "#":
        return message + ": Tcl comment ends with a backslash"
    if text.startswith("::", start):
        start += 2
    head = "tvf::VERBATIM"
    if not text.startswith(head, start):
        return message
    i = start + len(head)
    if i == len(text) or text[i] not in " \t":
        return message
    while i < len(text) and text[i] in " \t":
        i += 1
    if i < len(text) and text[i] == "{":
        return message + ": braced tvf::VERBATIM has a continuation or trailing tokens"
    return message + ": tvf::VERBATIM requires a literal braced argument for static extraction"


class TvfTokens(list):
    """Keep the original literal map available when re-lexing a protected body."""

    def __init__(self, tokens, literals, source_file):
        super().__init__(tokens)
        self.literals = literals
        self.source_file = source_file


class TvfLiterals:
    """One logical SVRF stream, with a reversible map to the original script."""

    def __init__(self, text, ranges):
        self.source = text
        self.ranges = ranges
        self.starts = []
        offset = 0
        for start, stop in ranges:
            self.starts.append(offset)
            offset += stop - start + 1

    @cached_property
    def text(self):
        return "\n".join(self.source[start:stop] for start, stop in self.ranges)

    def physical(self, offset):
        index = bisect_right(self.starts, offset) - 1
        return self.ranges[index][0] + offset - self.starts[index]

    def logical(self, offset):
        index = bisect_right(self.ranges, (offset, len(self.source))) - 1
        return self.starts[index] + offset - self.ranges[index][0]

    def map_tokens(self, tokens, source_file, base=0):
        from .tokens import LiteralBreak, TokenType

        result = TvfTokens(tokens, self, source_file)
        for i, t in enumerate(result):
            begin, end = t.offset + base, t.end_offset + base
            t.offset, t.end_offset = self.physical(begin), self.physical(end)
            t.line, t.col = source_file.position(t.offset)
            t.end_line, t.end_col = source_file.position(t.end_offset)
            if t.type == TokenType.NEWLINE and t.end_offset - t.offset > end - begin:
                # The inserted separator has no physical width. The next
                # token can start many Tcl lines after the closing brace.
                result[i] = LiteralBreak(t)
                result[i].resume = (t.end_offset, t.end_line, t.end_col)
        return result


def tvf_prefix(text):
    """Yield (kind, start, end): literal SVRF ranges or the first nonliteral command."""
    i = 0
    while i < len(text):
        trivia = _TRIVIA.match(text, i)
        if trivia:
            i = trivia.end()
            continue
        comment = _COMMENT.match(text, i)
        if comment:
            if comment.group().endswith("\\"):
                yield "tcl", i, len(text)
                return
            i = comment.end()
            continue
        word = _VERBATIM.match(text, i)
        if not word:
            yield "tcl", i, len(text)
            return
        start = j = word.end()
        depth = 1
        while depth:
            special = _SPECIAL.search(text, j)
            if not special:
                yield "unterminated", i, len(text)
                return
            j = special.end()
            if special[0] == "\\":
                if text[j:j+1] in ("\r", "\n"):
                    # Tcl substitutes this even inside braces. It is not verbatim SVRF.
                    yield "tcl", i, len(text)
                    return
                j += 1
            else:
                depth += 1 if special[0] == "{" else -1
        stop = j - 1
        while j < len(text) and text[j] in " \t":
            j += 1
        if j < len(text) and text[j] not in ";\r\n":
            yield "tcl", i, len(text)
            return
        yield "literal", start, stop
        i = j
