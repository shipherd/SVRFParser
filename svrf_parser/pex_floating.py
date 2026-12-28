"""Floating-net extraction modes and reduced-depth settings."""

from . import ast
from .measurement_fields import argument, head, scalar_end
from .name_syntax import SpelledName
from .pex_slots import _boundary, _issue, _name, _name_end, _peek
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


FLOATING = ("PEX", "EXTRACT", "FLOATING", "NETS")
DEPTH = FLOATING + ("REDUCED", "DEPTH")
HEADS = {FLOATING, DEPTH}
_MODES = {"GROUNDED", "ALL", "REDUCED", "REMOVE"}
_DEPTHS = {"MAX", "MIN"}
_SETTINGS = {"GROUNDED": "SCALE", "MAX": "THRESHOLD"}
_IGNORE = {"IGNORE_PORT_TEXT"}
_KEYS = _MODES | _IGNORE | set(_SETTINGS.values())


def _reserved(p, i):
    # MAX and MIN also name scalar functions.
    return (p.tokens[i].type == T.STRING or head(p, i, _KEYS)
            or head(p, i, _DEPTHS) and p.tokens[i+1].raw != "("
            or _boundary(p, i, value=True))


def _scalar(p, key):
    i = _peek(p)
    end = scalar_end(p, i, _reserved)
    # Guard operator-led continuations before the expression parser claims their RHS.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value")
    if p.tokens[i].type == T.IDENT and end == _name_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i+1, end):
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
    p.pos = i+1
    values = [_scalar(p, key)] if key in _SETTINGS.values() else []
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    depth = tuple(words) == DEPTH
    i = _peek(p)
    if not head(p, i, _DEPTHS if depth else _MODES) or _boundary(p, i, value=True):
        _issue(p, i, "Expected MAX or MIN" if depth else "Expected GROUNDED, ALL, REDUCED or REMOVE")
    args = [_option(p, i)]
    i = _peek(p)
    setting = _SETTINGS.get(args[0].kind)
    if setting and head(p, i, {setting}) and not _boundary(p, i):
        args.append(_option(p, i))
        i = _peek(p)
    if not depth and head(p, i, _IGNORE) and not _boundary(p, i, value=True):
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
    for role, value in fields(node):
        v._validate_value(value, scope, context=role)
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(value, lookup=lookup, on_error=v.error)
        if tuple(node.keywords) == FLOATING and x is not None and x <= 0:
            v.error("semantic.directive.invalid_value", "SCALE requires a positive factor", value)
