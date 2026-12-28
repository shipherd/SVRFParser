"""Analog and digital RC reduction controls."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


ANALOG = ("PEX", "REDUCE", "ANALOG")
DIGITAL = ("PEX", "REDUCE", "DIGITAL")
HEADS = {ANALOG, DIGITAL}
_ERRORS = ("DELAY_ERROR", "NOISE_ERROR")
_KEYS = {"YES", "NO", "FORCE", *_ERRORS}
_DETAILS = {"MLAYER", "RLAYER", "RLENGTH", "RLOCATION", "RTHICKNESS", "RWIDTH"}


def _boundary(p, i, *, required=False):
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
    # A required field may precede 'AND A B', but must not take A from 'A AND B'.
    if required and p._field_starts_statement(op):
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
    # Check before definition lookahead can join a dangling qualifier to the next row.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _issue(p, j, "Expected a qualified name in PEX REDUCE")
            j += 2
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, required=True)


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
    values = [_scalar(p, key)] if key in _ERRORS else []
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    if tuple(words) == ANALOG and head(p, i, {"FORCE"}) and not _boundary(p, i):
        args.append(_option(p, i))
        i = _peek(p)
    if not head(p, i, {"NO"} if args else {"YES", "NO"}) or _boundary(p, i, required=True):
        _issue(p, i, "Expected NO after FORCE" if args else "Expected YES or NO in " + " ".join(words))
    args.append(_option(p, i))
    i = _peek(p)
    if args[-1].kind == "YES":
        for key in _ERRORS:
            if head(p, i, {key}) and not _boundary(p, i):
                args.append(_option(p, i))
                i = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        if option.arguments:
            yield "scalar", option.arguments[0]


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for _, value in fields(node):
        v._validate_value(value, scope, context="scalar")
        constant_number(value, lookup=lookup, on_error=v.error)


def finish(v, statements):
    enabled, details = set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words in HEADS and node.arguments[0].kind == "YES":
            enabled.add(region)
        elif words == ("PEX", "NETLIST"):
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption) and arg.kind.split()[0] in _DETAILS:
                    details.append((arg, region))
    for option, region in details:
        if coverage(enabled, region):
            v.warning("semantic.pex.reduce_netlist", "Netlist detail ignored with RC reduction", option)
