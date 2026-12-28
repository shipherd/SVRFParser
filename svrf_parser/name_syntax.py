"""Bounded scans of SVRF names shared by statement headers and operands."""

from . import ast
from .tokens import TokenType as TT

NAME_PART_TYPES = (TT.IDENT, TT.STRING, TT.NUMBER)
_FOLD = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def ascii_name_key(value):
    return value.translate(_FOLD)


def matches_name(pattern, name, wildcard="*"):
    """Match one SVRF wildcard (zero or more characters); other symbols are literal."""
    parts = pattern.split(wildcard)
    if len(parts) == 1:
        return name == pattern
    if not name.startswith(parts[0]) or not name.endswith(parts[-1]):
        return False
    start, end = len(parts[0]), len(name)-len(parts[-1])
    for part in parts[1:-1]:
        at = name.find(part, start, end)
        if at < 0:
            return False
        start = at + len(part)
    return start <= end


class SpelledName(str):
    """An identifier with its original token spelling for the formatter."""
    __slots__ = ("spelling",)

    def __new__(cls, value, spelling):
        result = super().__new__(cls, value)
        result.spelling = spelling
        return result

    def __getnewargs__(self):
        return str(self), self.spelling


def spelled_name(tokens, first, end, canonical):
    spelling = tokens[first].raw if end == first+1 else "".join(
        t.raw for t in tokens[first:end] if t.type != TT.NEWLINE)
    return canonical if spelling == canonical else SpelledName(canonical, spelling)


def decimal_layer(name, site):
    if not (isinstance(name, str) and name.isascii() and name.isdecimal()):
        return None
    if (site.source_text or "")[:1] in {"'", '"'}:
        return None
    return name.lstrip("0") or "0"


def in_layer_range(digits):
    return len(digits) < 7 or len(digits) == 7 and digits <= "1048575"


def layer_name_key(value):
    if isinstance(value, str) and value and not any(c in value for c in "$*?"):
        return False, ascii_name_key(value)
    return None


def original_layer_key(value):
    return (True, str(value)) if type(value) is int else layer_name_key(value)


def connect_layer_key(value, site):
    digits = decimal_layer(value, site)
    return (True, digits) if digits is not None else layer_name_key(value)


def layer_operand_key(value):
    if isinstance(value, (ast.LayerRef, ast.StringLiteral, ast.NumberLiteral)):
        name = value.name if isinstance(value, ast.LayerRef) else str(value.value)
        return connect_layer_key(name, value)
    return None


def name_part_value(token):
    if token.type == TT.IDENT:
        return str(token.value if token.raw is None else token.raw).upper()
    if token.type == TT.STRING:
        return token.value
    if token.type == TT.NUMBER:
        return str(token.raw)
    return None


def scan_name_end(tokens, idx, limit):
    if idx >= limit or tokens[idx].type not in NAME_PART_TYPES:
        return None
    while True:
        idx += 1
        while idx < limit and tokens[idx].type == TT.NEWLINE:
            idx += 1
        if idx == limit or tokens[idx].type != TT.SYMBOL or tokens[idx].value not in {":", "::"}:
            return idx
        idx += 1
        while idx < limit and tokens[idx].type == TT.NEWLINE:
            idx += 1
        if idx == limit or tokens[idx].type not in NAME_PART_TYPES:
            return None


def name_from_span(tokens, start, end, *, preserve_case=False):
    if preserve_case:
        return "".join(t.value if t.type == TT.STRING else t.raw for t in tokens[start:end] if t.type != TT.NEWLINE)
    if end == start + 1:
        return name_part_value(tokens[start])
    return "".join(token.value if token.type == TT.SYMBOL else name_part_value(token)
                   for token in tokens[start:end] if token.type != TT.NEWLINE)
