"""Original input layer names and patterns for optical layout geometry."""

from . import ast
from .lvs_options import _bad_field
from .measurement_fields import next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .rule_groups import closed_string
from .semantic_original_layers import require_original
from .tokens import TokenType as T


HEADS = {("LAYOUT", "PHOTONICS", "LAYER"), ("LAYOUT", "GRATING", "LAYER")}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    command = " ".join(words)
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        # Check a dangling qualifier before definition lookahead can join it
        # to a following assignment or rule on the next line.
        end = i + 1
        while t.type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _bad_field(p, end, "Expected a qualified layer name in " + command)
            end += 2
        if (p._field_definition(i) or next_field_infix(p, i)
                or t.raw == "(" and p._segmenter.starts_infix_line(i)):
            break
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "A layer name in " + command)
        if t.raw == "*":
            _bad_field(p, i, "Layer patterns must be quoted")
        if t.type == T.NUMBER or t.type == T.SYMBOL and t.raw != "}":
            _bad_field(p, i, "Expected an original layer name in " + command)
        if t.type not in {T.IDENT, T.STRING}:
            break
        if (t.type == T.IDENT and end == i + 1
                and (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)):
            break
        for j in range(i, end, 2):
            part = p.tokens[j]
            if part.type == T.STRING and not closed_string(part.raw):
                _bad_field(p, j, "Unterminated quoted layer name")
        p.pos = end
        if end > i + 1:
            name = name_from_span(p.tokens, i, end)
            layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        else:
            layer = ast.StringLiteral(t.value) if t.type == T.STRING else ast.LayerRef(t.raw.upper())
        args.append(p._finish_node(layer, i))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an original layer name", node)
        return
    message = " ".join(node.keywords) + " requires an original input layer"
    for layer in node.arguments:
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        elif "*" not in name:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
            require_original(v, layer, scope, "semantic.layout_optics.original_layer", message)
