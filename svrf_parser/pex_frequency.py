"""Global and per-layer PEX fracture frequencies."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number
from .tokens import TokenType as T


HEADS = {("PEX", "FRACTURE")}
_KEYS = {"FREQUENCY"}
_INVALID = "semantic.directive.invalid_value"


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    # A dangling qualifier in a malformed field must not prefix the next row's assignment.
    if t.type in NAME_PART_TYPES and p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    # Include wrapped fields, but leave definitions and operations on either row intact.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _layer(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a layer name or FREQUENCY")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified layer name")
    if _boundary(p, i):
        _issue(p, i, "Expected FREQUENCY in PEX FRACTURE")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    # A calibrated selector need not have a local SVRF layer declaration.
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def _frequency(p, start):
    p.pos = start + 1
    i = p._next_non_newline_index()
    # GeometryOption groups signed literals when formatting.
    grouped = not _boundary(p, i) and p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or _boundary(p, j):
        _issue(p, i, "Expected a frequency in hertz")
    p.pos = j + 1
    x = p.tokens[j].value
    value = p._finish_node(ast.NumberLiteral(-x if sign == "-" else x), i)
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after frequency")
    return p._finish_node(ast.GeometryOption("FREQUENCY", [value]), start)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while not head(p, i, _KEYS) or next_field_infix(p, i):
        args.append(_layer(p, i))
        i = p._next_non_newline_index()
    args.append(_frequency(p, i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX FRACTURE frequency")
    return ast.Directive(words, args, **p._loc(start))


def _name(layer):
    return layer.value if isinstance(layer, ast.StringLiteral) else layer.name


def validate(v, node, scope):
    for layer in node.arguments[:-1]:
        if not _name(layer):
            v.error(_INVALID, "Expected a nonempty fracture layer name", layer)
    value, = node.arguments[-1].arguments
    hertz = constant_number(value)
    if hertz is None or hertz <= 0:
        v.error(_INVALID, "Expected a positive frequency in hertz", value)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        # The global default and explicit layers occupy separate slots.
        for site in node.arguments[:-1] or [node]:
            key = None if site is node else ascii_name_key(_name(site))
            if key == "":
                continue
            owners = seen.setdefault(key, set())
            level = coverage(owners, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.pex.duplicate_frequency", "Repeated PEX FRACTURE frequency", site)
            owners.add(region)
