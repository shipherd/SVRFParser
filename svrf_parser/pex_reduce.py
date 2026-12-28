"""Thresholds for PEX resistance and mutual inductance reduction."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, head, next_field_infix, reject_bracket_field, scalar_end
from .name_syntax import NAME_PART_TYPES
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


MINRES = ("PEX", "REDUCE", "MINRES")
MINMUTUAL = ("PEX", "REDUCE", "MINMUTUAL")
HEADS = {MINRES, MINMUTUAL}
_FLAGS = {"COMBINE": "LAYERWISE", "SHORT": "FIXEDNODES"}
_KEYS = set(_FLAGS) | set(_FLAGS.values())
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad_field(p, i, message):
    if p.tokens[i].raw == "[":
        p.pos = i
        reject_bracket_field(p, "A PEX reduction")
    # Claim wrapped options, but not a following definition or command.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].type == T.NEWLINE:
            end = p._next_non_newline_index(end)
            if not head(p, end, _KEYS) and p.tokens[end].type != T.NUMBER:
                break
        else:
            end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    # Definition lookahead can otherwise attach a dangling qualifier to the next row.
    if p.tokens[i].type == T.IDENT:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _bad_field(p, j, "Expected a qualified name in PEX REDUCE")
            j += 2
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _option(p, i):
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    args = []
    flag = None
    i = _peek(p)
    if tuple(words) == MINRES:
        if not head(p, i, _FLAGS) or next_field_infix(p, i):
            _bad_field(p, i, "Expected COMBINE or SHORT in PEX REDUCE MINRES")
        args.append(_option(p, i))
        flag = _FLAGS[args[0].kind]
        i = _peek(p)
    elif _boundary(p, i):
        # The existing MINMUTUAL contract diagnoses an empty directive semantically.
        return ast.Directive(words, args, **p._loc(start))

    if scalar_end(p, i, _reserved) is None:
        _bad_field(p, i, command + " requires a numeric threshold")
    args.append(argument(p, _KEYS, command, "a numeric threshold", numeric=True))
    i = _peek(p)
    if flag and head(p, i, {flag}) and not next_field_infix(p, i):
        args.append(_option(p, i))
        i = _peek(p)
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    resistance = tuple(node.keywords) == MINRES
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "PEX REDUCE MINMUTUAL requires a numeric threshold", node)
        return
    threshold = node.arguments[1 if resistance else 0]
    v._validate_value(threshold, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    value = constant_number(threshold, lookup=lookup, on_error=v.error)
    if value is None:
        return
    if resistance and value < 0:
        v.error(_INVALID, "MINRES requires a nonnegative resistance", threshold)
    elif not resistance and not 0 < value < 1:
        v.error(_INVALID, "MINMUTUAL requires a coupling coefficient strictly between 0 and 1", threshold)
