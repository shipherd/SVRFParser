"""PEX extraction temperatures and optional coefficient range."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, SpelledName
from .preprocessor_guards import compatible, configuration_rows
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T


HEADS = {("PEX", "EXTRACT", "TEMPERATURE")}
_KEYS = {"RANGE"}
_FUNCTIONS = PARSER_SPEC.table("function_like_names")
_BOOLEANS = PARSER_SPEC.table("prefix_boolean_ops") | {"NOT"}
_EXPECTED = "Expected a numeric temperature"


def _boundary(p, i):
    t = p.tokens[i]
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
    # A prefix boolean with both inputs does not own the preceding temperature.
    if head(p, op, _BOOLEANS):
        rhs = atom_end(p, p._next_non_newline_index(op+1))
        if (rhs is not None and atom_end(p, rhs) is not None
                and not p._field_definition(rhs) and not p._field_starts_statement(rhs)):
            return False
    return True


def _issue(p, i, message=_EXPECTED):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p, start=None):
    i = p._next_non_newline_index(start)
    # Do not take the next row's assignment as the end of a qualified variable.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i+1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _issue(p, j, "Expected a qualified variable name")
            j += 2
    return i


def _term(p, start):
    # Guard each factor before the expression parser can take a new statement as its RHS.
    i = start
    quoted = False
    while True:
        while p.tokens[i].raw in {"+", "-", "!", "~"}:
            i += 1
        if p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i):
            _issue(p, start)
        end = atom_end(p, i)
        if (end is not None and p.tokens[i].type == T.IDENT and p.tokens[end].raw == "("
                and (p.tokens[end-1].end_offset == p.tokens[end].offset or p.tokens[i].value in _FUNCTIONS)):
            end = atom_end(p, end)
        if end is None:
            _issue(p, start)
        for j in range(i+1, end):
            quoted |= p.tokens[j].type == T.STRING
            if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::", "$"}
                    and (p.tokens[j].type == T.STRING or head(p, j, _KEYS) or _boundary(p, j))):
                _issue(p, start)
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"*", "/", "%", "^"}:
            break
        i = _peek(p, op+1)
    p.pos = start
    try:
        value = argument(p, _KEYS, "PEX EXTRACT TEMPERATURE", "a numeric temperature", numeric=True, bp=36)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _temperature(p, start, *, split_signs=False):
    value = _term(p, start)
    while True:
        i = p._next_non_newline_index()
        op = p.tokens[i]
        if op.raw not in {"+", "-"}:
            return value
        # In a list, "a -b" starts another field; "a-b" and "a - b" are arithmetic.
        if value.end_offset < op.offset and (split_signs or op.end_offset == p.tokens[i+1].offset):
            return value
        right = _term(p, _peek(p, i+1))
        value = p._finish_node(ast.BinaryOp(op.raw, value, right), start)


def corner_temperatures(p):
    """The XACT list accepts the same signed expressions, but no RANGE."""
    values = []
    i = _peek(p)
    while not _boundary(p, i):
        if head(p, i, {"RANGE", "DP", "TEMPERATURE"}):
            _issue(p, i, "Unexpected qualifier in corner temperatures")
        values.append(_temperature(p, i))
        i = _peek(p)
    if not values:
        _issue(p, i)
    return values


def _range(p, start):
    # Only reconsider spaced signs if ordinary arithmetic leaves too few fields.
    for split in (False, True):
        p.pos = start+1
        values = []
        for j in range(3):
            i = _peek(p)
            if not split and j and _boundary(p, i):
                break
            values.append(_temperature(p, i, split_signs=split and j < 2))
        else:
            return p._finish_node(ast.GeometryOption("RANGE", values), start)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    while not _boundary(p, i):
        if head(p, i, _KEYS):
            if len(args) != 1:
                _issue(p, i, "RANGE requires one preceding temperature")
            args.append(_range(p, i))
            i = _peek(p)
            if not _boundary(p, i):
                _issue(p, i, "Unexpected field after temperature range")
            break
        args.append(_temperature(p, i))
        i = _peek(p)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            for value in arg.arguments:
                yield "scalar", value
        else:
            yield "scalar", arg


def validate_values(v, values, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for value in values:
        v._validate_value(value, scope, context="scalar")
        constant_number(value, lookup=lookup, on_error=v.error)


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _EXPECTED, node)
        return
    validate_values(v, (value for _, value in fields(node)), scope)


def finish(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS or not node.arguments:
            continue
        if any(compatible(owner, region) for owner in seen):
            v.warning("semantic.pex.duplicate_temperature", "Repeated PEX EXTRACT TEMPERATURE", node)
        seen.add(region)
