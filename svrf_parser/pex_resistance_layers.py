"""Named layers for bar-via resistance modeling and open circuits."""

from . import ast
from .drc_print import _postfix, _statement
from .exceptions import ParseError
from .layout_cell_lists import name_value
from .layout_input_layers import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_slots import _name
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "RESISTANCE", "BAR", "VIA"), ("PEX", "RESISTANCE", "OPEN", "LAYER")}


def _boundary(p, i):
    t = p.tokens[i]
    config = p._segmenter.config
    if t.raw == "(":
        op = atom_end(p, i)
        return op is not None and (_postfix(p, op) or head(p, op, config.infix_words))
    if t.type not in NAME_PART_TYPES:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    op = _name_end(p, i)
    if p.tokens[op].raw in {":", "::"}:
        return False
    if _statement(p, i) or _postfix(p, op):
        return True
    if not next_field_infix(p, i):
        return False
    # A comparison follows a postfix measurement; a prefix one still needs its input.
    if p.tokens[op].value == "NOT":
        measure = p._next_non_newline_index(op+1)
        if head(p, measure, config.measurement_ops):
            return _postfix(p, measure)
    return t.type == T.NUMBER or not _prefix_operation(p, op)


def _issue(p, i, message):
    # Keep assignments and operations inside a rejected group in the error node.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    layers = []
    while not _boundary(p, i := p._next_non_newline_index()):
        if p.tokens[i].type not in {T.IDENT, T.STRING}:
            _issue(p, i, "Expected a layer name in " + " ".join(words))
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified layer name")
        for j in range(i, end, 2):
            part = p.tokens[j]
            if part.type == T.STRING and not closed_string(part.raw):
                _issue(p, j, "Unterminated layer name")
            if part.type == T.IDENT and "?" in part.raw:
                _issue(p, j, "Quote wildcard layer names")
        layers.append(_name(p, i, end))
    if not layers:
        _issue(p, i, "Expected a layer name in " + " ".join(words))
    return ast.Directive(words, layers, **p._loc(start))


def fields(node):
    for layer in node.arguments:
        yield "layer", layer


def validate(v, node, scope):
    for layer in node.arguments:
        name = name_value(layer)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
