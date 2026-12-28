"""User units for physical quantities, independent of database precision."""

from decimal import Decimal

from . import ast
from .layer_fields import boundary, issue, signed_operand
from .measurement_fields import head
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import literal_decimal
from .pex_net_selectors import _boundary, _name_end
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number
from .tokens import TokenType as T


_PREFIXES = ("A", "F", "P", "N", "U", "M", "", "K", "MEG", "G", "T")
_FACTORS = {
    "CAPACITANCE": {prefix + "F" for prefix in _PREFIXES},
    "INDUCTANCE": {prefix + "H" for prefix in _PREFIXES},
    "RESISTANCE": {prefix + "OHM" for prefix in _PREFIXES},
    "LENGTH": {"U", "MIL", "MM", "CM", "INCH", "M"},
}
HEADS = {("UNIT", quantity) for quantity in _FACTORS}
# Larger prefixes are valid as symbols only, not as numeric inductance scales.
_HENRIES = {Decimal(f"1e-{i}") for i in range(0, 19, 3)}
_EXPECTED = "Expected a unit factor or numeric literal"
_INVALID = "semantic.directive.invalid_value"


def _scale(p, i, quantity):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            issue(p, end, "Incomplete qualified name")
    if head(p, i, _FACTORS[quantity]):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption(t.value, []), i)

    # UNIT does not permit variable substitution, even for a numeric field.
    j = p._next_non_newline_index(i + 1) if t.raw in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or p.tokens[j+1].raw in {":", "::"}:
        issue(p, i, _EXPECTED)
    return signed_operand(p, i, _EXPECTED)


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if not boundary(p, i):
        node.arguments.append(_scale(p, i, words[1]))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            issue(p, i, "Unexpected field after unit scale")
    return node


def fields(node):
    for arg in node.arguments:
        yield ("scalar" if isinstance(arg, ast.NumberLiteral) else "literal"), arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _EXPECTED, node)
        return
    arg = node.arguments[0]
    if isinstance(arg, ast.NumberLiteral):
        value = constant_number(arg)
        if value is None or value <= 0:
            v.error(_INVALID, "Expected a positive unit scale", arg)
        elif node.keywords[1] == "INDUCTANCE":
            written = literal_decimal(arg)
            if (written if written is not None else Decimal(str(value))) not in _HENRIES:
                v.error(_INVALID, "Unsupported numeric inductance scale", arg)


def finish(v, statements):
    seen = {words: set() for words in HEADS if words[1] != "INDUCTANCE"}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        owners = seen.get(tuple(node.keywords))
        if owners is None:
            continue
        level = coverage(owners, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.unit_scales.duplicate", "Repeated unit scale for the same quantity", node)
        owners.add(region)
