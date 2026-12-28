"""Named fill layers and the deprecated DUMMY spelling."""

from . import ast, layout_optics
from .semantic_original_layers import require_original


HEADS = {("LAYOUT", "FILL", "LAYER"), ("LAYOUT", "DUMMY", "LAYER")}


def parse(p, words, end) -> ast.Directive:
    # The optical layer lists have the same name grammar and statement boundaries.
    return layout_optics.parse(p, words, end)


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an original layer name", node)
        return
    message = " ".join(node.keywords) + " requires an original input layer"
    for layer in node.arguments:
        quoted = isinstance(layer, ast.StringLiteral)
        name = layer.value if quoted else layer.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        elif "*" in name:
            if not quoted:
                v.error("semantic.directive.invalid_value", "Quote the entire layer pattern", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
            require_original(v, layer, scope, "semantic.layout_fill_layers.original_layer", message)
