"""Literal warning count for DFM LEFDEF input."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import constant_number, integral_literal
from .tokens import TokenType as T


HEADS = {("DFM", "LEFDEF", "WARNING", "LIMIT")}


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end + 1].type in NAME_PART_TYPES:
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    # A dangling qualifier must not attach to a definition on the next row.
    if p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    return (p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i + 1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        t = p.tokens[end]
        if t.type in NAME_PART_TYPES:
            end = _name_end(p, end)
        elif t.raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif t.raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        sign = p.tokens[i].raw
        j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
        if p.tokens[j].type != T.NUMBER or j != i and _boundary(p, j):
            _issue(p, i, "Expected a numeric warning limit")
        p.pos = j + 1
        number = p.tokens[j].value
        args.append(p._finish_node(ast.NumberLiteral(-number if sign == "-" else number), i))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after DFM LEFDEF WARNING LIMIT")
    return ast.Directive(words, args, **p._loc(start))


def _positive_integer(field):
    count = constant_number(field)
    return count is not None and count > 0 and count.is_integer() and integral_literal(field)


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a numeric warning limit", node)
        return
    field, = node.arguments
    if not _positive_integer(field):
        v.error("semantic.directive.invalid_value", "Expected a positive integer warning limit", field)
