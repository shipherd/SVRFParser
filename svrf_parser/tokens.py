"""Token model for the reconstructed regex-based SVRF lexer."""

from enum import Enum, auto
from math import isfinite


class OutOfRangeReal(float):
    """A source real whose nonzero finite magnitude cannot be stored in a float."""
    __slots__ = ("spelling",)

    def __new__(cls, spelling):
        value = super().__new__(cls, spelling)
        value.spelling = spelling
        return value

    def __str__(self):
        return self.spelling

    def __neg__(self):
        raw = self.spelling
        return type(self)(raw[1:] if raw.startswith("-") else "-"+raw.lstrip("+"))

    def __reduce__(self):
        return type(self), (self.spelling,)


def number_value(raw):
    if "." not in raw and "e" not in raw.lower():
        # Python may cap decimal-to-int conversion, including leading zeros.
        try:
            return int(raw)
        except ValueError:
            digits = raw.lstrip("0") or "0"
            if len(digits) <= 309:
                return int(digits)
            return OutOfRangeReal(raw)
    value = float(raw)
    if not isfinite(value) or value == 0 and raw.lower().partition("e")[0].strip("0."):
        return OutOfRangeReal(raw)
    return value


class TokenType(Enum):
    IDENT = auto()
    NUMBER = auto()
    STRING = auto()
    SYMBOL = auto()
    PREPROCESSOR = auto()
    ENCRYPTED = auto()
    TVF_BODY = auto()
    LITHO_BODY = auto()
    FORMAT_TEXT = auto()
    TVF_SCRIPT = auto()
    RULE_COMMENT = auto()
    INVALID = auto()
    NEWLINE = auto()
    EOF = auto()
    SHELL_TEXT = auto()


def rebase_tokens(tokens, line, col, offset):
    for token in tokens:
        if token.line == 1:
            token.col += col - 1
        if token.end_line == 1:
            token.end_col += col - 1
        token.line += line - 1
        token.end_line += line - 1
        token.offset += offset
        token.end_offset += offset


class Token:
    __slots__ = (
        "type",
        "value",
        "line",
        "col",
        "end_line",
        "end_col",
        "offset",
        "end_offset",
        "raw",
    )

    def __init__(
        self,
        type,
        value,
        line,
        col,
        end_line=None,
        end_col=None,
        offset=0,
        end_offset=0,
        raw=None,
    ):
        self.type = type
        self.value = value
        self.line = line
        self.col = col
        self.end_line = line if end_line is None else end_line
        self.end_col = col if end_col is None else end_col
        self.offset = offset
        self.end_offset = end_offset
        self.raw = value if raw is None else raw

    def __repr__(self):
        return (
            f"Token({self.type.name}, {self.value!r}, "
            f"L{self.line}:{self.col}-L{self.end_line}:{self.end_col}, "
            f"raw={self.raw!r})"
        )


class LiteralBreak(Token):
    """Logical newline between braced TVF literals; the intervening Tcl is not SVRF."""

    __slots__ = ("resume",)

    def __init__(self, eof):
        super().__init__(TokenType.NEWLINE, "\n", eof.line, eof.col, offset=eof.offset,
                         end_offset=eof.offset, raw="")
        self.resume = None


def verbatim_tokens(tokens, start, end, source=""):
    """Keep source spelling; without source, retain token adjacency but not discarded trivia."""
    if source:
        a, b = tokens[start].offset, tokens[end-1].end_offset
        literals = getattr(tokens, "literals", None)
        if literals is not None:
            return literals.text[literals.logical(a):literals.logical(b)]
        if source.startswith("#!"):
            pieces = []
            for i in range(start,end):
                t = tokens[i]
                if isinstance(t,LiteralBreak) and t.resume is not None and t.resume[0] <= b:
                    pieces.append(source[a:t.offset])
                    a = t.resume[0]
            if pieces:
                return "\n".join([*pieces, source[a:b]])
        return source[a:b]
    parts = []
    for i in range(start, end):
        if i > start and tokens[i-1].end_offset < tokens[i].offset:
            parts.append(" ")
        parts.append("\n" if isinstance(tokens[i], LiteralBreak) else str(tokens[i].raw))
    return "".join(parts)
