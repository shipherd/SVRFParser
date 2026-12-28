"""Bulk pin and LVS layer selectors for ideal extraction."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .tokens import TokenType as T


HEADS = {("PEX", "EXTRACT", "BULK")}


def _attached(p, i):
    return p.tokens[i - 1].end_offset == p.tokens[i].offset


def _qualifier(p, i):
    return p.tokens[i].raw == "::" or p.tokens[i].raw == ":" and _attached(p, i)


def _name_end(p, i):
    end = i + 1
    while _qualifier(p, end):
        if (p.tokens[end + 1].type not in NAME_PART_TYPES
                or _attached(p, end) and not _attached(p, end + 1)):
            break
        end += 2
    return end


def _boundary(p, i, *, in_selectors=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    # Neither the terminator nor an attached pin is a layer operand of a following AND.
    if in_selectors and t.type == T.IDENT and t.value == "IDEAL" and not _qualifier(p, i + 1):
        return p._field_definition(i)
    attached_pin = in_selectors and p.tokens[i - 1].raw == ":" and _attached(p, i)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or not attached_pin and next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i + 1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, in_selectors=True):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        # Never restart at a command-shaped component of a qualified selector.
        end = _name_end(p, end) if p.tokens[end].type in NAME_PART_TYPES else end + 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _selector(p, start):
    pin = p.tokens[start].raw == ":"
    i = p._next_non_newline_index(start + 1) if pin else start
    t = p.tokens[i]
    expected = "Expected a bulk pin name" if pin else "Expected a bulk selector or IDEAL"
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, expected)
    end = _name_end(p, i)
    if _qualifier(p, end):
        _issue(p, end, "Incomplete qualified bulk name")
    bare = t.type == T.IDENT and end == i + 1
    # General lookahead can join a separated pin prefix to the previous name.
    if p.tokens[p._next_non_newline_index(end)].raw != ":" and _boundary(p, i, in_selectors=True):
        _issue(p, i, expected)
    if pin and bare and t.value == "IDEAL":
        _issue(p, i, "Expected a pin name before IDEAL")
    p.pos = end
    if not pin and bare and t.value in {"ALL", "IDEAL"}:
        return p._finish_node(ast.GeometryOption(t.value, []), i)
    if t.type == T.STRING and end == i + 1:
        value = ast.StringLiteral(t.value)
    elif pin:
        value = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
    else:
        name = name_from_span(p.tokens, i, end)
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    value = p._finish_node(value, i)
    return p._finish_node(ast.GeometryOption(":", [value]), start) if pin else value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    all_selected = False
    while True:
        i = p._next_non_newline_index()
        field = _selector(p, i)
        option = field.kind if isinstance(field, ast.GeometryOption) else None
        if option == "IDEAL":
            if not args:
                _issue(p, i, "Expected a bulk selector before IDEAL")
            args.append(field)
            break
        if all_selected or args and option == "ALL":
            _issue(p, i, "ALL cannot be combined with other bulk selectors")
        all_selected = option == "ALL"
        args.append(field)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX EXTRACT BULK")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for field in node.arguments[:-1]:
        if isinstance(field, ast.GeometryOption):
            if field.kind == "ALL":
                v.warning("semantic.pex.deprecated_bulk_all", "Deprecated bulk selector ALL is ignored", field)
            elif isinstance(field.arguments[0], ast.StringLiteral) and not field.arguments[0].value:
                v.error("semantic.directive.invalid_value", "Expected a nonempty pin name", field.arguments[0])
        else:
            name = field.name if isinstance(field, ast.LayerRef) else field.value
            if not name:
                v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", field)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)
