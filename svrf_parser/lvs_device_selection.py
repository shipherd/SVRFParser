"""LVS device recognition controls keyed by seed layer name."""

from . import ast
from .lvs_options import _bad_field
from .lvs_select_devices import selection_boundary
from .measurement_fields import reject_bracket_field
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .tokens import TokenType as T


HEADS = {("LVS", action, "DEVICE", "BY", "SEED", "LAYER") for action in ("SELECT", "UNSELECT")}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    layers = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
            break
        # A dangling qualifier must not take the next row's assignment or rule name.
        end = i + 1
        while t.type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
            if p.tokens[end + 1].type not in NAME_PART_TYPES:
                _bad_field(p, end, "Expected a seed layer name in " + command)
            end += 2
        if selection_boundary(p, i, seed=True):
            break
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "A seed layer name in " + command)
        if t.type not in {T.IDENT, T.STRING}:
            _bad_field(p, i, "Expected a seed layer name in " + command)
        p.pos = end
        if end == i + 1:
            layer = ast.StringLiteral(t.value) if t.type == T.STRING else ast.LayerRef(t.raw.upper())
        else:
            name = name_from_span(p.tokens, i, end)
            layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        layers.append(p._finish_node(layer, i))
    if not layers:
        _bad_field(p, i, command + " requires a seed layer name")
    return ast.Directive(words, layers, **p._loc(start))


def validate(v, node, scope):
    # Selection lists accumulate; unselection can remove a previously selected layer.
    for layer in node.arguments:
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty seed layer name", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
