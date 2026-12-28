"""Physical layers with an optional constant resistance."""

from . import ast
from .measurement_fields import argument, scalar_end
from .name_syntax import SpelledName
from .pex_net_selectors import _issue, _name_end
from .pex_slots import _boundary, _name
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "IDEAL")}
_LAYER = "Expected a layer name in PEX IDEAL"
_VALUE = "Expected a numeric resistance in PEX IDEAL"


def _peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in {T.IDENT, T.STRING}:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified name")
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or _boundary(p, i, value=True)


def _resistance(p, i):
    end = scalar_end(p, i, _reserved)
    # Guard an operator-led continuation before it can consume the next definition.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, _VALUE)
    if p.tokens[i].type == T.IDENT and end == _name_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, _VALUE)
    value = argument(p, (), "PEX IDEAL", "a numeric resistance", numeric=True)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = _peek(p)
    if _boundary(p, i, value=True):
        return ast.Directive(words, [], **p._loc(start))
    if p.tokens[i].type not in {T.IDENT, T.STRING}:
        _issue(p, i, _LAYER)
    end = _name_end(p, i)
    for j in range(i, end, 2):
        token = p.tokens[j]
        if token.type == T.STRING and not closed_string(token.raw):
            _issue(p, j, "Unterminated layer name")
        if token.type == T.IDENT and "?" in token.raw:
            _issue(p, j, "Quote wildcard names")
    args = [_name(p, i, end)]
    i = _peek(p)
    if not _boundary(p, i, value=True):
        args.append(_resistance(p, i))
        i = _peek(p)
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after PEX IDEAL")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for i, arg in enumerate(node.arguments):
        yield ("scalar" if i else "layer"), arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _LAYER, node)
        return
    layer = node.arguments[0]
    name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
    if name:
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
    else:
        v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
    if len(node.arguments) == 2:
        value = node.arguments[1]
        v._validate_value(value, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        constant_number(value, lookup=lookup, on_error=v.error)
