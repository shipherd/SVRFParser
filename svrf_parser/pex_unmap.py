"""Physical layers excluded from automatic PEX name mapping."""

from . import ast
from .pex_net_selectors import _issue, _name_end
from .pex_slots import _boundary, _name
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "UNMAP")}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    layers = []
    while True:
        i = p._next_non_newline_index()
        named = p.tokens[i].type in {T.IDENT, T.STRING}
        # Check the qualifier before lookahead can borrow the next definition.
        if named:
            end = _name_end(p, i)
            if p.tokens[end].raw in {":", "::"}:
                _issue(p, end, "Incomplete qualified layer name")
        if _boundary(p, i, value=named):
            break
        if not named:
            _issue(p, i, "Expected a layer name in PEX UNMAP")
        for j in range(i, end, 2):
            token = p.tokens[j]
            if token.type == T.STRING and not closed_string(token.raw):
                _issue(p, j, "Unterminated layer name")
            if token.type == T.IDENT and "?" in token.raw:
                _issue(p, j, "Quote wildcard names")
        layers.append(_name(p, i, end))
    if not layers:
        _issue(p, i, "Expected a layer name in PEX UNMAP")
    return ast.Directive(words, layers, **p._loc(start))


def fields(node):
    for layer in node.arguments:
        yield "layer", layer


def validate(v, node, scope):
    for layer in node.arguments:
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
