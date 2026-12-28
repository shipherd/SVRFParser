"""Numeric directive fields with source-preserving names and bounded recovery."""

from . import ast
from .exceptions import ParseError
from .lvs_limits import _boundary as _limit_boundary, _name_end
from .lvs_netlist_property import _postfix_measure
from .measurement_fields import argument, atom_end, head, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .tokens import TokenType as T


def boundary(p, i, *, field=False):
    if p.tokens[i].raw == "[":
        return head(p, p._next_non_newline_index(i+1), {"PROPERTY"})
    if _limit_boundary(p, i, field=field):
        return True
    if p.tokens[i].type not in NAME_PART_TYPES and p.tokens[i].raw != "(":
        return False
    # A postfix selection owns its input even when its next token is a
    # comparison rather than another layer.
    op = atom_end(p, i)
    if op is None:
        return False
    if head(p, op, {"WITH"}):
        key = p._next_non_newline_index(op+1)
        if head(p, key, {"WIDTH"}):
            return p.tokens[p._next_non_newline_index(key+1)].raw in p._segmenter.config.comparison_symbols
    if head(p, op, {"NET"}):
        name = p._next_non_newline_index(op+1)
        if p.tokens[name].type == T.STRING:
            end = p._next_non_newline_index(name+1)
            return (p.tokens[end].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
                    or p.tokens[end].raw == "}" or p._field_definition(end) or p._field_starts_statement(end))
    if head(p, op, {"COPY"}):
        j = p._next_non_newline_index(op+1)
        return not p._segmenter.can_start_expression_token(p.tokens[j]) or p._field_definition(j)
    return _postfix_measure(p, op)


def issue(p, i, message):
    end = i
    while True:
        tail = _name_end(p, end)
        if p.tokens[end].type in NAME_PART_TYPES and p.tokens[tail].raw in {":", "::"}:
            tail += 1
        elif boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or tail
        end = p._next_non_newline_index(tail)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            issue(p, end, "Expected a qualified name")
    return i


def reserved(p, i):
    if p.tokens[i].raw == "$":
        return boundary(p, i+1)
    return p.tokens[i].type == T.STRING or boundary(p, i, field=True)


def read(p, i, command, label, reserved=reserved):
    # A qualified variable can end before a separate parenthesized operation,
    # even when its first component is also the name of a numeric function.
    name = _name_end(p, i)
    if (name > i+1 and p.tokens[name].raw == "("
            and p.tokens[name-1].end_offset != p.tokens[name].offset):
        end = name
    else:
        end = scalar_end(p, i, reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), reserved)
    if end is None or any(
        p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
        and reserved(p, j) for j in range(i+1, end)
    ):
        issue(p, i, command + " requires " + label)
    try:
        value = argument(p, (), command, label, numeric=True)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text and ref.name != ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value
