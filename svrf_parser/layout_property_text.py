"""GDSII text attributes and case-sensitive OASIS property names."""

from . import ast, directive_scalars
from .command_dictionary import compact_field_part
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import constant_number, integral_literal
from .rule_groups import closed_string
from .tokens import TokenType as T


TEXT = ("LAYOUT", "PROPERTY", "TEXT")
OASIS = (*TEXT, "OASIS")
HEADS = {TEXT, OASIS}
_INVALID = "semantic.directive.invalid_value"


def _separator(token):
    return token.type == T.SYMBOL and token.raw in {":", "::"}


def _name_end(p, i):
    end = i + 1
    while True:
        sep = p._next_non_newline_index(end)
        if _separator(p.tokens[sep]):
            part = p.tokens[sep+1]
            # A trailing separator cannot borrow the next statement's name.
            if (part.type not in NAME_PART_TYPES or p.tokens[end-1].end_offset == p.tokens[sep].offset
                    and p.tokens[sep].end_offset != part.offset):
                return sep
            end = sep + 2
        elif (p.tokens[end-1].type != T.STRING and p.tokens[end-1].end_offset == p.tokens[end].offset
              and compact_field_part(p.tokens[end], False)):
            end += 1
        else:
            return end


def _counted_and(p, op):
    # A counted AND has just one input, even when its comparison wraps.
    if not head(p, op, {"AND"}):
        return False
    left = p._next_non_newline_index(op + 1)
    end = atom_end(p, left)
    return (end is not None and not p._field_starts_statement(left)
            and p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols)


def _boundary(p, i):
    t = p.tokens[i]
    if t.type == T.RULE_COMMENT:
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and not _counted_and(p, end)
                and (_postfix(p, end) or head(p, end, {"NOT"}) or directive_scalars.boundary(p, i)))
    if t.type not in NAME_PART_TYPES:
        return directive_scalars.boundary(p, i)
    end = _name_end(p, i)
    if _separator(p.tokens[end]):
        return False
    if p._field_definition(i) or t.type == T.IDENT and end == i+1 and p._field_starts_statement(i):
        return True
    if end != i+1 and atom_end(p, i) != end:
        return False
    if next_field_infix(p, i):
        # Count operands after the entire operator, including a leading NOT.
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end+1)
            if head(p, op, p._segmenter.config.measurement_ops):
                return _postfix(p, op)
        return not (_prefix_operation(p, end) or _counted_and(p, end))
    # Scalar lookahead sees a bare keyword before a wrapped qualifier.
    wrapped_head = end > i+1 and p.tokens[i+1].type == T.NEWLINE and p._field_starts_statement(i)
    return _postfix(p, end) or not wrapped_head and directive_scalars.boundary(p, i)


def _issue(p, i, message, *, site=None):
    end = i
    while not _boundary(p, end):
        t = p.tokens[end]
        if t.raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is None:
                p.pos = end
                reject_bracket_field(p, "A text property")
            end = close + 1
        elif t.raw == "(":
            end = atom_end(p, end) or end + 1
        elif t.type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i if site is None else site]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _property_name(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected an OASIS property name")
    end = _name_end(p, i)
    if _separator(p.tokens[end]):
        _issue(p, i, "Incomplete OASIS property name", site=end)
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING:
            if not closed_string(part.raw):
                _issue(p, i, "Unterminated OASIS property name", site=j)
            if end > i+1 and not part.value:
                _issue(p, i, "Empty OASIS property name component", site=j)
            continue
        if part.raw in {"+", "*", "$", "~", "?"} or part.type == T.IDENT and "?" in part.raw:
            _issue(p, i, "Quote operators in an OASIS property name", site=j)
    p.pos = end
    if t.type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = "".join(part.raw for part in p.tokens[i:end] if part.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(name), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if tuple(words) == OASIS:
        while not _boundary(p, i):
            args.append(_property_name(p, i))
            i = p._next_non_newline_index()
    elif not _boundary(p, i):
        sign = p.tokens[i].raw
        j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
        if p.tokens[j].type != T.NUMBER or j != i and _boundary(p, j):
            _issue(p, i, "Expected a numeric text attribute")
        p.pos = j+1
        value = p.tokens[j].value
        args.append(p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after LAYOUT PROPERTY TEXT")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        label = "an OASIS property name" if tuple(node.keywords) == OASIS else "a numeric text attribute"
        v.error("semantic.directive.missing_argument", "Expected " + label, node)
    elif tuple(node.keywords) == TEXT:
        field, = node.arguments
        value = constant_number(field)
        if not integral_literal(field) or value is not None and (value <= 0 or not value.is_integer()):
            v.error(_INVALID, "Expected a positive integer text attribute", field)
    else:
        for field in node.arguments:
            if isinstance(field, ast.StringLiteral) and not field.value:
                v.error(_INVALID, "Expected a nonempty OASIS property name", field)
