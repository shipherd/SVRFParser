"""Coordinate forms of LAYOUT WINDOW and LAYOUT WINDEL."""

from . import ast, layer_fields
from .scalar_values import constant_number, scoped_lookup
from .substitute_polygon import invalid_ring


HEADS = {("LAYOUT", "WINDOW"), ("LAYOUT", "WINDEL")}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while not layer_fields.boundary(p, i := p._next_non_newline_index()):
        args.append(layer_fields.signed_operand(p, i, "Expected a signed coordinate"))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "scalar", arg


def validate(v, node, scope):
    args = node.arguments
    if len(args) < 4:
        v.error("semantic.directive.missing_argument", "Expected at least two coordinate pairs", node)
        return
    if len(args) % 2:
        v.error("semantic.directive.argument_shape", "Expected complete coordinate pairs", node)
        return

    guards = v.symbol_table.guards
    numeric = scoped_lookup(v.scalar_values, scope, guards)
    nonscalar = scoped_lookup(v.depth_shapes, scope, guards)
    coords = []
    for arg in args:
        value = None if isinstance(arg, ast.StringLiteral) else constant_number(arg, lookup=numeric)
        coords.append(value)
        if value is not None:
            continue
        if isinstance(arg, ast.LayerRef):
            # There are no option words here. Even a keyword must resolve as a name.
            v._warn_unknown_reference("semantic.reference.undefined", arg.name, arg, scope,
                                      context="scalar", quoted=True)
            if not nonscalar(arg) and (not scope.knows_layer_like(arg.name) or scope.knows_variable(arg.name)):
                continue
        v.error("semantic.layout_shape.coordinate", "Expected a numeric coordinate", arg)

    if len(coords) == 4:
        # An unknown value on one axis does not prevent checking the other.
        for i in (2, 3):
            if coords[i] is not None and coords[i-2] is not None and coords[i] <= coords[i-2]:
                v.error("semantic.directive.polygon_rectangle",
                        "Expected the upper-right corner after the lower-left corner", args[i])
                break
    elif invalid_ring(coords):
        v.error("semantic.layout_shape.polygon", "Coordinates must form a simple polygon", args[0])
