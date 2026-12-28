"""PEX pin order sources and their optional flags."""

from . import ast
from .command_dictionary import match_selector_command, match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "PIN", "ORDER")}
_SOURCES = {"LAYOUT", "SOURCE", "FILE"}
_KEYS = _SOURCES | {"NOXREF", "ALLPINS"}


def _coordinate_pair_end(p, i):
    for _ in range(2):
        i = p._next_non_newline_index(i)
        if p.tokens[i].type == T.IDENT:
            i = atom_end(p, i)
            if i is None:
                return None
        else:
            if p.tokens[i].raw in {"+", "-"}:
                i = p._next_non_newline_index(i+1)
            if p.tokens[i].type != T.NUMBER:
                return None
            i += 1
    return p._next_non_newline_index(i)


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i):
        return True
    if next_field_infix(p, i):
        # Distinguish a following infix expression from a field followed by AND a b.
        op = atom_end(p, i)
        if not field or not p._field_starts_statement(op):
            return True
        right = atom_end(p, p._next_non_newline_index(op+1))
        return (right is None or not p._segmenter.can_start_expression_token(p.tokens[right])
                or p._field_definition(right) or p._field_starts_statement(right))
    if t.type != T.IDENT or p._compact_field_end(i, path=True) != i+1 or p.tokens[i+1].raw in {":", "::"}:
        return False
    if t.value in {"LAYOUT", "SOURCE"}:
        # SOURCE PATH starts a command, but SOURCE followed by PATH = ... does not.
        j = p._next_non_newline_index(i+1)
        hit = (match_selector_command if field else match_tokens)(p.tokens, i)
        if not hit or p._field_definition(j):
            return False
        # Only standalone TEXT can end after two erase coordinates.
        if field and hit[0].name == "LAYOUT TEXT":
            end = _coordinate_pair_end(p, hit[1])
            if end is not None and _boundary(p, end):
                return False
        return True
    return p._field_starts_statement(i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i):
    if head(p, i, _KEYS) and p._compact_field_end(i, path=True) == i+1 and not _boundary(p, i, field=True):
        return p.tokens[i].value
    return None


def _filename(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete pin order filename")
    if t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Unterminated pin order filename")
    value = None if _key(p, i) or _boundary(p, i, field=True) else p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a pin order filename after FILE")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    source = _key(p, i)
    if source not in _SOURCES:
        _issue(p, i, "Expected LAYOUT, SOURCE or FILE in PEX PIN ORDER")
    p.pos = i+1
    values = [_filename(p)] if source == "FILE" else []
    args = [p._finish_node(ast.GeometryOption(source, values), i)]
    for flag in ("NOXREF", "ALLPINS"):
        if source == "LAYOUT" or flag == "NOXREF" and source != "FILE":
            continue
        i = p._next_non_newline_index()
        if _key(p, i) == flag:
            p.pos = i+1
            args.append(p._finish_node(ast.GeometryOption(flag, []), i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX PIN ORDER")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for name in node.arguments[0].arguments:
        if isinstance(name, ast.StringLiteral) and not name.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty pin order filename", name)
