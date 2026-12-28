"""Named layers saved in the persistent hierarchical database."""

from . import ast
from .measurement_fields import named_layers
from .offgrid import layer_type

CONNECTIVITY = ("LVS", "DB", "CONNECTIVITY", "LAYER")
HEADS = {("LVS", "DB", "LAYER"), CONNECTIVITY}


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    layers = named_layers(p, " ".join(words))
    return ast.Directive(words, layers, **p._loc(start))


def validate(v, node, scope):
    connectivity = tuple(node.keywords) == CONNECTIVITY
    for layer in node.arguments:
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error("semantic.lvs_db.name", "Expected a nonempty layer name", layer)
            continue
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if connectivity and layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error("semantic.lvs_db.polygon", "LVS DB CONNECTIVITY LAYER requires a polygon layer", layer)
