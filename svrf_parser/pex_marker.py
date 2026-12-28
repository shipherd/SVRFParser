"""Default and per-calibrated-layer marker settings."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_net_selectors import _boundary as _selector_boundary, _name_end
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "MARKER")}
_MODES = {"NONE", "ANCHOR", "MASK", "EXTRACT", "LEE"}


def _boundary(p, i):
    if head(p, i, _MODES):
        # Bare MASK and ANCHOR dispatch as directives, not left operands.
        # Only a complete command such as MASK SVDB DIRECTORY takes precedence.
        if p._starts_line_statement_at(i):
            return match_tokens(p.tokens, i) is not None
        return next_field_infix(p, i) and not _prefix_operation(p, i+1)
    return _selector_boundary(p, i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a calibrated name or marker mode")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name in PEX MARKER")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated calibrated name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if not _boundary(p, i) and not head(p, i, _MODES):
        args.append(_name(p, i))
        i = p._next_non_newline_index()
    # An omitted mode means NONE; keep only fields present in the source.
    if head(p, i, _MODES) and not _boundary(p, i):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX MARKER")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def _selector(node):
    if node.arguments and not isinstance(node.arguments[0], ast.GeometryOption):
        arg = node.arguments[0]
        return arg, arg.value if isinstance(arg, ast.StringLiteral) else arg.name
    return node, None


def validate(v, node, scope):
    site, name = _selector(node)
    if name == "":
        v.error("semantic.directive.invalid_value", "Expected a nonempty calibrated name", site)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        site, name = _selector(node)
        if name == "":
            continue
        # Named settings override the all-layer default regardless of order.
        key = None if name is None else ascii_name_key(name)
        owners = seen.setdefault(key, set())
        level = coverage(owners, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex.duplicate_marker", "Repeated PEX MARKER setting", site)
        owners.add(region)
