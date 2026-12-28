"""Capacitance scales, wrapping and internal node prefixes for PEX netlists."""

from decimal import Decimal

from . import ast, directive_scalars, layer_fields, unit_scales
from .exceptions import ParseError
from .numeric_expression import integral_operand, literal_decimal
from .measurement_fields import atom_end, head
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_netlist import NETLIST
from .pex_netlist_comments import SIMPLE
from .preprocessor_guards import compatible, configuration_rows, coverage, coverage_excluding
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


UNIT = (*NETLIST, "CAPACITANCE", "UNIT")
LINEWRAP = (*NETLIST, "LINEWRAP")
PREFIX = (*NETLIST, "NODE", "PREFIX")
HEADS = {UNIT, LINEWRAP, PREFIX}
_SCALES = {1e-18, 1e-15, 1e-12, 1e-9, 1e-6, 1e-3, 1, 1e3, 1e6, 1e9, 1e12}
_INVALID = "semantic.directive.invalid_value"


def _peek(p):
    i = p._next_non_newline_index()
    # A dangling qualifier cannot borrow a separate definition's first word.
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            directive_scalars.issue(p, end, "Incomplete qualified name")
    return i


def _postfix(p, op):
    # Unlike prefix ANGLE and SIZE, these forms need the preceding layer.
    if op is None:
        return False
    if head(p, op, {"ANGLE"}):
        return p.tokens[p._next_non_newline_index(op+1)].raw in p._segmenter.config.comparison_symbols
    return head(p, op, {"SIZE"}) and head(p, p._next_non_newline_index(op+1), {"BY"})


def _reserved(p, i):
    return head(p, i, {"NO"}) or directive_scalars.reserved(p, i) or _postfix(p, atom_end(p, i))


def _boundary(p, i, *, field=False):
    return directive_scalars.boundary(p, i, field=field) or _postfix(p, atom_end(p, i))


def _recover(p, i, error):
    # The shared scalar recovery window can include the next layer operand.
    while error.recovery_end is not None and i < error.recovery_end:
        end = atom_end(p, i)
        if _postfix(p, end):
            error.recovery_end = error.recovery_limit = i
            return
        if p.tokens[i].raw == "[":
            end = (p._segmenter.closing_bracket(i) or i) + 1
        elif end is None and p.tokens[i].raw == "(":
            return
        i = p._next_non_newline_index(end or i+1)


def _reject(p, i, end, message):
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _selection(p, i):
    op = atom_end(p, i)
    if op is None or not head(p, op, {"NET", "WITH"}):
        return False
    # NET AREA RATIO starts its own operation, not a postfix NET selection.
    key = p._next_non_newline_index(op+1)
    return not (p.tokens[op].value == "NET" and head(p, key, {"AREA"})
                and head(p, p._next_non_newline_index(key+1), {"RATIO"}))


def _field(p, i, words):
    if words == UNIT:
        if head(p, i, unit_scales._FACTORS["CAPACITANCE"]):
            return unit_scales._scale(p, i, "CAPACITANCE")
        expected = "Expected a unit factor or numeric literal"
        j = p._next_non_newline_index(i+1) if p.tokens[i].raw in {"+", "-"} else i
        if j != i and _boundary(p, j, field=True):
            _reject(p, i, j, expected)
        if p.tokens[j].type != T.NUMBER or p.tokens[j+1].raw in {":", "::"}:
            directive_scalars.issue(p, i, expected)
        return layer_fields.signed_operand(p, i, expected)
    if words == PREFIX:
        if p.tokens[i].type not in {T.IDENT, T.STRING}:
            directive_scalars.issue(p, i, "Expected a node prefix string")
        return layer_fields.operand(p, i, tag=True)
    if head(p, i, {"NO"}):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("NO", []), i)
    value = directive_scalars.read(p, i, " ".join(words), "NO or a character count", _reserved)
    # The general expression parser also permits bracketed property formulas.
    for j in range(i, p.pos):
        if p.tokens[j].raw == "[":
            _reject(p, j, p.pos, "Use parentheses in a character count")
    return value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    first = _peek(p)
    if not _boundary(p, first, field=True):
        try:
            args.append(_field(p, first, tuple(words)))
            i = _peek(p)
            # Once the field is complete, a selection owns its left operand.
            if not _boundary(p, i) and not _selection(p, i):
                directive_scalars.issue(p, i, "Unexpected field after " + " ".join(words))
        except ParseError as error:
            _recover(p, first, error)
            raise
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for value in node.arguments:
        literal = isinstance(value, (ast.GeometryOption, ast.TraceName, ast.StringLiteral))
        yield ("literal" if literal else "scalar"), value


def _exact_scale(value):
    # A nearby decimal can round to a supported power of ten.
    exact = literal_decimal(value)
    return exact is None or exact == Decimal(str(constant_number(value)))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    value, = node.arguments
    if isinstance(value, ast.GeometryOption):
        return
    words = tuple(node.keywords)
    if words == PREFIX:
        text = value.value if isinstance(value, ast.StringLiteral) else value.name
        if not text or any(c in " \t\n\r\v\f" for c in text):
            v.error(_INVALID, "Expected a nonempty node prefix without whitespace", value)
    elif words == UNIT:
        if constant_number(value) not in _SCALES or not _exact_scale(value):
            v.error(_INVALID, "Unsupported numeric capacitance unit", value)
    else:
        v._validate_value(value, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        if x is not None and (x < 80 or not x.is_integer() or not integral_operand(value, lookup)):
            v.error(_INVALID, "Expected NO or an integer count of at least 80", value)


def _possible_number(node):
    if not isinstance(node, ast.VariableDef):
        return False
    if node.environment:
        return True
    if len(node.values) != 1 or isinstance(node.values[0], ast.StringLiteral):
        return False
    value, = node.values
    if isinstance(value, ast.NumberLiteral):
        return constant_number(value) is not None
    # Only a closed expression that fails to produce a finite number proves
    # a range failure. Leave unresolved references and other errors alone.
    if any(isinstance(item, ast.LayerRef) for item in value.walk()):
        return True
    issues = []
    result = constant_number(value, on_error=lambda code, *_: issues.append(code))
    return result is not None or bool(issues)


def _wrap_refs(node):
    if node.arguments:
        for ref in node.arguments[0].walk():
            if isinstance(ref, ast.LayerRef):
                yield ref


def _check_inputs(v, statements, inputs):
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, (ast.VariableDef, ast.LayerDef, ast.LayerAssignment)):
            binding = inputs.get(node.name.upper())
            if binding is not None:
                invalid, possible = binding
                (possible if not certain or _possible_number(node) else invalid).add(region)
        elif certain and isinstance(node, ast.Directive) and tuple(node.keywords) == LINEWRAP:
            for ref in _wrap_refs(node):
                invalid, possible = inputs[ref.name.upper()]
                if not any(compatible(r, region) for r in possible) and coverage(invalid, region) == 2:
                    v.error(_INVALID, "Expected one finite numeric value for a character count", ref)


def finish(v, statements):
    seen = {UNIT: set(), PREFIX: set()}
    views, others, prefixes = set(), set(), []
    inputs = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words == LINEWRAP:
            for ref in _wrap_refs(node):
                inputs.setdefault(ref.name.upper(), (set(), set()))
        elif words in {NETLIST, SIMPLE}:
            args = node.arguments
            index = 2 if isinstance(args[0], ast.GeometryOption) else 1
            if index < len(args) and isinstance(args[index], ast.GeometryOption):
                (views if args[index].kind == "CALIBREVIEW" else others).add(region)
        elif words in seen:
            level = coverage(seen[words], region)
            if level:
                report = v.error if level == 2 else v.warning
                code = "semantic.pex.duplicate_capacitance_unit" if words == UNIT else "semantic.pex.duplicate_node_prefix"
                report(code, "Repeated " + " ".join(words), node)
            seen[words].add(region)
            if words == PREFIX:
                prefixes.append((node, region))

    if inputs:
        _check_inputs(v, statements, inputs)

    # A prefix is useful if any compatible output in the configuration uses it.
    for node, region in prefixes:
        if coverage_excluding(others, views, region):
            v.warning("semantic.pex.node_prefix_format", "NODE PREFIX is ignored without CALIBREVIEW output", node)
