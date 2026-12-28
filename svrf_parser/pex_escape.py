"""Literal character lists for PEX netlist escaping and mapping."""

import re

from . import ast
from .exceptions import ParseError
from .lexer import _ESCAPE_MAP
from .measurement_fields import atom_end, head, next_field_infix
from .tokens import TokenType as T


ESCAPE = ("PEX", "NETLIST", "ESCAPE", "CHARACTERS")
MAP = ("PEX", "NETLIST", "CHARACTER", "MAP")
HEADS = {ESCAPE, MAP}
_ESCAPED = re.compile(r"""\\(\r\n?|[\n\\'"nrt])""")


def _field(p, i):
    """Return a keyword, an empty string for an operand, or None at a boundary."""
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
            or p._field_definition(i) or next_field_infix(p, i)):
        return None
    if t.raw == "(":
        end = atom_end(p, i)
        if end is not None and head(p, end, p._segmenter.config.infix_words):
            return None
    if t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}:
        if t.value in {"OFF", "NONE", "REMOVE"} and p._compact_field_end(i, path=True) == i+1:
            return t.value
        if p._field_starts_statement(i):
            return None
    return ""


def _next_field(p):
    i = p._next_non_newline_index()
    return i, _field(p, i)


def _issue(p, i, message):
    end = i
    while _field(p, end) is not None:
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _characters(p, i, mapping):
    t = p.tokens[i]
    raw = t.raw
    if t.type != T.STRING or mapping and raw[0] != '"':
        _issue(p, i, "Expected a double-quoted character list" if mapping else "Expected a quoted character list or OFF")
    value = t.value
    if len(raw) < 2 or raw[-1] != raw[0]:
        _issue(p, i, "Unterminated character list")
    if "\\" in raw:
        # The normal string lexer drops unknown escapes. Here the backslash is itself a character.
        body = raw[1:-1]
        if (len(body) - len(body.rstrip("\\"))) % 2:
            _issue(p, i, "Unterminated character list")
        value = _ESCAPED.sub(lambda m: _ESCAPE_MAP.get(m[1], "\n"), body)
    p.pos = i+1
    return p._finish_node(ast.StringLiteral(value), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    mapping = tuple(words) == MAP
    args = []
    i, key = _next_field(p)
    if key == ("NONE" if mapping else "OFF"):
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(key, []), i))
        i, key = _next_field(p)
    elif key is not None:
        if not mapping or key != "REMOVE":
            args.append(_characters(p, i, mapping))
            i, key = _next_field(p)
        if mapping and key == "REMOVE":
            j = p._next_non_newline_index(i+1)
            if _field(p, j) is None:
                _issue(p, j, "Expected a character list after REMOVE")
            value = _characters(p, j, True)
            args.append(p._finish_node(ast.GeometryOption("REMOVE", [value]), i))
            i, key = _next_field(p)
    if key is not None:
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a character list or switch", node)
    mapping = tuple(node.keywords) == MAP
    for arg in node.arguments:
        for value in arg.arguments if isinstance(arg, ast.GeometryOption) else (arg,):
            # Mapping ignores spaces and any unpaired trailing character.
            if not value.value or mapping and not value.value.strip(" "):
                v.error("semantic.directive.invalid_value", "Expected a nonempty character list", value)
