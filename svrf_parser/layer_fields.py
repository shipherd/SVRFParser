"""Read consecutive layer fields without claiming the next statement."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_ignore_inductance import _statement_head
from .pex_net_selectors import _boundary, _name_end
from .pex_slots import _name, _prefix_operation
from .rule_groups import closed_string
from .tokens import TokenType as T


def _before_prefix(p, i):
    # Keep the last list item before "AND A B", but leave "A AND B" intact.
    if not next_field_infix(p, i) or p._field_definition(i) or _statement_head(p, i):
        return False
    op = atom_end(p, i)
    return _prefix_operation(p, op) and not _statement_head(p, p._next_non_newline_index(op+1))


def issue(p, i, message):
    end = i
    while not _boundary(p, end):
        # Do not restart at an assignment nested inside a rejected field.
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def operand(p, i, tag=False):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES or tag and t.type == T.NUMBER:
        issue(p, i, "Expected an ELAYER tag" if tag else "Expected a layer name or number")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        issue(p, end, "Incomplete qualified name")
    if t.type == T.NUMBER:
        if end != i+1 or not t.raw.isdecimal():
            issue(p, i, "Expected an integer layer number")
        p.pos = end
        return p._finish_node(ast.NumberLiteral(t.value), i)
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            issue(p, j, "Unterminated name")
        if part.type == T.IDENT and "?" in part.raw:
            issue(p, j, "Quote wildcard names")
    if not tag or t.type == T.STRING and end == i+1:
        return _name(p, i, end)
    p.pos = end
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def signed_operand(p, i, message="Expected an original layer number"):
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER:
        return operand(p, i, False)
    if j != i and _boundary(p, j) and not _before_prefix(p, j):
        issue(p, i, message)
    p.pos = j + 1
    value = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i)



def boundary(p, i):
    # MASK can name an input layer. Only the complete MASK SVDB DIRECTORY
    # header starts a directive here.
    if (p.tokens[i].value == "MASK" and not match_tokens(p.tokens, i)
            and not p._field_definition(i) and not next_field_infix(p, i)):
        return False
    return _boundary(p, i) and not _before_prefix(p, i)
