"""Thresholds for coupled-capacitance reduction."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "REDUCE", "CC")}
_MODES = {"ABSOLUTE", "RATIO", "NO"}
_JOINS = {"AND", "OR"}
_KEYS = _MODES | _JOINS | {"SCALE"}
_INVALID = "semantic.directive.invalid_value"


def _connector(p, i):
    # AND/OR followed by layer operands starts an independent operation.
    if not head(p, i, _JOINS):
        return False
    j = p._next_non_newline_index(i + 1)
    return (head(p, j, _KEYS) or not p._segmenter.can_start_expression_token(p.tokens[j])
            or p._field_definition(j) or p._field_starts_statement(j) or next_field_infix(p, j))


def _boundary(p, i, *, value=False):
    t = p.tokens[i]
    if head(p, i, _JOINS):
        return not _connector(p, i)
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if op is None or not head(p, op, p._segmenter.config.infix_words):
            return False
    elif next_field_infix(p, i):
        op = atom_end(p, i)
    else:
        return False
    if _connector(p, op):
        return False
    # Leave 'A AND B' intact, but a required value may precede 'AND A B'.
    if value and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op + 1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _issue(p, j, "Expected a qualified name in PEX REDUCE CC")
            j += 2
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, value=True)


def _scalar(p, key):
    i = _peek(p)
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value")
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, key + " requires a numeric value")
    value = argument(p, _KEYS, key, "a numeric value", numeric=True)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i + 1
    values = [] if key == "NO" or key in _JOINS else [_scalar(p, key)]
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = _peek(p)
    if not head(p, i, _MODES) or _boundary(p, i, value=True):
        _issue(p, i, "Expected ABSOLUTE, RATIO or NO in PEX REDUCE CC")
    args = [_option(p, i)]
    i = _peek(p)
    if args[0].kind == "ABSOLUTE":
        if _connector(p, i):
            args.append(_option(p, i))
            i = _peek(p)
            if not head(p, i, {"RATIO"}) or _boundary(p, i):
                _issue(p, i, "Expected RATIO after " + args[-1].kind)
        if head(p, i, {"RATIO"}) and not _boundary(p, i):
            args.append(_option(p, i))
            i = _peek(p)
    if args[0].kind != "NO" and head(p, i, {"SCALE"}) and not _boundary(p, i):
        args.append(_option(p, i))
        i = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX REDUCE CC")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        if option.arguments:
            yield "scalar", option.arguments[0]


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for option in node.arguments:
        if not option.arguments:
            continue
        value, = option.arguments
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error)
        if x is None:
            continue
        if option.kind == "ABSOLUTE" and x <= 0:
            v.error(_INVALID, "ABSOLUTE requires a positive capacitance", value)
        elif option.kind == "RATIO" and not 0 <= x <= 1:
            v.error(_INVALID, "RATIO must be between 0 and 1", value)


def finish(v, statements):
    owners = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        level = coverage(owners, region)
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.pex.duplicate_reduce_cc", "Repeated PEX REDUCE CC", node)
        owners.add(region)
