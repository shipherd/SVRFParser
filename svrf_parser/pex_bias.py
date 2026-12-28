"""Preferred bias direction for a calibrated layer."""

from . import ast
from .measurement_fields import head, reject_bracket_field
from .name_syntax import ascii_name_key
from .pex_net_selectors import _boundary, _issue as _field_issue, _name_end
from .pex_slots import _boundary as _operand_boundary
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "BIAS", "PREFERRED", "DIRECTION")}
_DIRECTIONS = {"HORIZONTAL", "VERTICAL", "REFERENCE"}


def _issue(p, i, message):
    # Keep an assignment inside an unclosed bracket on the malformed row.
    if p.tokens[i].raw == "[" and p._segmenter.closing_bracket(i) is None:
        p.pos = i
        reject_bracket_field(p, "A calibrated name")
    _field_issue(p, i, message)


def _name(p, *, target):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    end = _name_end(p, i) if t.type in {T.IDENT, T.STRING} else i
    if end != i and p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name in PEX BIAS PREFERRED DIRECTION")
    if end == i or head(p, i, _DIRECTIONS) or _operand_boundary(p, i, value=target):
        role = "target" if target else "reference"
        _issue(p, i, "Expected a calibrated " + role + " name in PEX BIAS PREFERRED DIRECTION")
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated calibrated name")
        if part.type == T.IDENT and "?" in part.raw:
            _issue(p, j, "Quote wildcard names")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if not head(p, i, _DIRECTIONS) or _boundary(p, i):
        _issue(p, i, "Expected HORIZONTAL, VERTICAL or REFERENCE in PEX BIAS PREFERRED DIRECTION")
    kind = p.tokens[i].value
    p.pos = i + 1
    values = [_name(p, target=False)] if kind == "REFERENCE" else []
    direction = p._finish_node(ast.GeometryOption(kind, values), i)
    target = _name(p, target=True)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX BIAS PREFERRED DIRECTION")
    return ast.Directive(words, [direction, target], **p._loc(start))


def fields(node):
    direction, target = node.arguments
    for reference in direction.arguments:
        yield "literal", reference
    yield "literal", target


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    for _, arg in fields(node):
        if not _text(arg):
            v.error("semantic.directive.invalid_value", "Expected a nonempty calibrated name", arg)


def finish(v, statements):
    # Only the target owns a setting. Reference directions and bias tables
    # can come from extraction inputs outside the deck.
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        target = node.arguments[1]
        name = _text(target)
        if not name:
            continue
        owners = seen.setdefault(ascii_name_key(name), set())
        level = coverage(owners, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex.duplicate_bias_direction", "Repeated bias direction for calibrated layer", target)
        owners.add(region)
