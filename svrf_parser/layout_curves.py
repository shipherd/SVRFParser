"""OASIS circle and multigon conversion settings."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import constant_number, integral_literal
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T

CIRCLE = ("LAYOUT", "CONVERT", "CIRCLE")
MULTIGON = ("LAYOUT", "CONVERT", "MULTIGON", "SAMPLE")
HEADS = {CIRCLE, MULTIGON}
_METHODS = {"DEVIATION", "EDGELENGTH"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i, *, after=False):
    scalar = directive_scalars.boundary(p, i, field=True)
    if scalar and after:
        return True
    if p.tokens[i].type not in NAME_PART_TYPES and p.tokens[i].raw != "(":
        return scalar
    op = atom_end(p, i)
    if op is None:
        return scalar
    # A prefix count operation supplies its own layer before the comparison.
    comparisons = p._segmenter.config.comparison_symbols
    if head(p, op, {"AND"}):
        layer = p._next_non_newline_index(op+1)
        if p.tokens[layer].raw in comparisons:
            return True
        end = atom_end(p, layer)
        if end is not None and p.tokens[p._next_non_newline_index(end)].raw in comparisons:
            return False
    if head(p, op, {"WITH", "NOT"}):
        kind, _, end = p._segmenter.expression_head(op)
        if kind == "neighbor":
            return after or p.tokens[p._next_non_newline_index(end)].raw in comparisons
    return scalar or head(p, op, {"SIZE"}) and head(p, p._next_non_newline_index(op+1), {"BY"})


def _bad_field(p, i, message):
    # Keep wrapped, repeated fields with this error, not the next definition.
    end = i
    while not _boundary(p, end, after=True):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _number(p, label):
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
    t = p.tokens[j]
    if t.type != T.NUMBER or _boundary(p, j):
        _bad_field(p, i, "Expected " + label)
    p.pos = j + 1
    return p._finish_node(ast.NumberLiteral(-t.value if sign == "-" else t.value), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if tuple(words) == CIRCLE:
        if head(p, i, {"AUTO"}) and not _boundary(p, i):
            p.pos = i + 1
            field = p._finish_node(ast.GeometryOption("AUTO", []), i)
        else:
            field = _number(p, "a vertex count or AUTO in LAYOUT CONVERT CIRCLE")
    else:
        if not head(p, i, _METHODS) or _boundary(p, i):
            _bad_field(p, i, "Expected DEVIATION or EDGELENGTH in LAYOUT CONVERT MULTIGON SAMPLE")
        method = p.tokens[i].value
        p.pos = i + 1
        # GeometryOption groups a negative scalar when printing it.
        j = p._next_non_newline_index()
        grouped = not _boundary(p, j) and p._take_field_token(T.SYMBOL, "(")
        value = _number(p, "a distance after " + method)
        if grouped and not p._take_field_token(T.SYMBOL, ")"):
            _bad_field(p, p._next_non_newline_index(), "Expected ')' after " + method + " value")
        field = p._finish_node(ast.GeometryOption(method, [value]), i)

    i = p._next_non_newline_index()
    if not _boundary(p, i, after=True):
        _bad_field(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, [field], **p._loc(start))


def validate(v, node, scope):
    field, = node.arguments
    if tuple(node.keywords) == CIRCLE:
        if isinstance(field, ast.GeometryOption):
            return
        count = constant_number(field, on_error=v.error, require_finite=True)
        if count is not None and (count < 4 or not count.is_integer() or not integral_literal(field)):
            v.error(_INVALID, "Expected an integer vertex count of at least 4", field)
    else:
        value, = field.arguments
        distance = constant_number(value, on_error=v.error, require_finite=True)
        if distance is not None and distance <= 0:
            v.error(_INVALID, "Expected a positive multigon sampling distance", value)


def check_circles(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != CIRCLE:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.layout_curves.duplicate_circle", "Repeated LAYOUT CONVERT CIRCLE", node)
        seen.add(region)
