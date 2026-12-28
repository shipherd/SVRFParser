"""PERC voltage propagation distance and the closed trace-enable controls."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head
from .name_syntax import SpelledName
from .numeric_expression import integral_operand
from .preprocessor_guards import compatible, configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


LIMIT = ("PERC", "VOLTAGE", "PROPAGATE", "DISTANCE", "LIMIT")
HEADS = {LIMIT}
ENABLE_HEADS = {
    ("PERC", "VOLTAGE", "TRACE", "DISTANCE", "ENABLE"),
    ("PERC", "VOLTAGE", "DISTANCE", "TRACE", "ENABLE"),
}


def _postfix(p, op, *, complete=False):
    if op is None:
        return False
    # These postfix operations take a comparison or BY instead of a second layer.
    if head(p, op, {"ANGLE"}):
        return p.tokens[p._next_non_newline_index(op+1)].raw in p._segmenter.config.comparison_symbols
    if complete and head(p, op, {"NET", "WITH"}):
        # NET AREA RATIO is a separate prefix operation.
        key = p._next_non_newline_index(op+1)
        return not (p.tokens[op].value == "NET" and head(p, key, {"AREA"})
                    and head(p, p._next_non_newline_index(key+1), {"RATIO"}))
    return head(p, op, {"SIZE"}) and head(p, p._next_non_newline_index(op+1), {"BY"})


def _reserved(p, i):
    return directive_scalars.reserved(p, i) or _postfix(p, atom_end(p, i))


def _distance(p, first, command):
    try:
        return directive_scalars.read(p, first, command, "a numeric distance limit", _reserved)
    except ParseError as error:
        # The shared reader bounds the scalar, but the default Pratt mode only
        # continues a sign across a newline before a bare number, not a group.
        if (error.token is None or error.token.type != T.NEWLINE
                or p.tokens[p.pos-1].raw not in {"+", "-"}):
            raise
        end = error.recovery_end
    p.pos = first
    try:
        value = p._parse_expression(35, stop_on_newline=False, context="scalar")
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise
    for ref in value.walk():
        if isinstance(ref, ast.LayerRef) and ref.source_text and ref.name != ref.source_text:
            ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _recover(p, i, error, *, complete):
    # Shared scalar recovery can stop at the operator instead of its layer.
    while error.recovery_end is not None and i < error.recovery_end:
        end = atom_end(p, i)
        if _postfix(p, end, complete=complete):
            error.recovery_end = error.recovery_limit = i
            return
        if p.tokens[i].raw == "[":
            end = (p._segmenter.closing_bracket(i) or i) + 1
        elif end is None and p.tokens[i].raw == "(":
            return
        i = p._next_non_newline_index(end or i+1)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    first = directive_scalars.peek(p)
    if not directive_scalars.boundary(p, first, field=True) and not _postfix(p, atom_end(p, first)):
        command = " ".join(words)
        try:
            args.append(_distance(p, first, command))
            i = directive_scalars.peek(p)
            if not directive_scalars.boundary(p, i) and not _postfix(p, atom_end(p, i), complete=True):
                directive_scalars.issue(p, i, "Unexpected field after " + command)
        except ParseError as error:
            _recover(p, first, error, complete=bool(args))
            raise
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        yield "scalar", field


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a voltage propagation distance limit", node)
        return
    field, = node.arguments
    v._validate_value(field, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    value = constant_number(field, lookup=lookup, on_error=v.error, require_finite=True)
    if value is not None and (value < 0 or not value.is_integer() or not integral_operand(field, lookup)):
        v.error("semantic.directive.invalid_value", "Expected a nonnegative integer distance limit", field)


def _numeric_input(node):
    if not isinstance(node, ast.VariableDef):
        return False
    if node.environment:
        return True
    if len(node.values) != 1:
        return False
    value, = node.values
    if isinstance(value, ast.StringLiteral):
        return False
    if isinstance(value, ast.NumberLiteral):
        return constant_number(value) is not None

    # Only a closed expression with no other numeric error proves a range failure.
    unknown = False

    def unresolved(*_):
        nonlocal unknown
        unknown = True

    return constant_number(value, lookup=unresolved, on_error=unresolved) is not None or unknown


def _check_inputs(v, value, region, inputs):
    for ref in value.walk():
        if not isinstance(ref, ast.LayerRef):
            continue
        rows = inputs.get(ref.name.upper())
        if not rows or any(ok and compatible(owner, region) for owner, ok in rows):
            continue
        if coverage({owner for owner, _ in rows}, region) == 2:
            v.error("semantic.directive.invalid_value", "Expected a numeric distance variable", ref)


def finish(v, statements):
    seen, enabled, possible = set(), set(), set()
    limits = []
    inputs = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        # Keep binding checks in source order, unlike the global trace setting.
        if isinstance(node, (ast.VariableDef, ast.LayerDef, ast.LayerAssignment)):
            inputs.setdefault(node.name.upper(), []).append((region, not certain or _numeric_input(node)))
            continue
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words == LIMIT:
            if certain and not isinstance(node.arguments[0], ast.NumberLiteral):
                _check_inputs(v, node.arguments[0], region, inputs)
            limits.append((node, region, certain))
        elif words in ENABLE_HEADS and len(node.arguments) == 1:
            mode, = node.arguments
            if type(mode) is not str or mode not in {"YES", "NO"}:
                continue
            if certain:
                if level := coverage(seen, region):
                    (v.error if level == 2 else v.warning)(
                        "semantic.perc.duplicate_voltage_trace", "Repeated PERC voltage trace setting", node)
                seen.add(region)
            if mode == "YES":
                (enabled if certain else possible).add(region)

    # Trace enabling is global and can follow the limit.
    for node, region, certain in limits:
        level = coverage(enabled, region)
        if level < 2:
            definite = certain and not level and not coverage(possible, region)
            (v.error if definite else v.warning)(
                "semantic.perc.voltage_trace_required", "Distance limit requires PERC VOLTAGE TRACE DISTANCE ENABLE YES",
                node)
