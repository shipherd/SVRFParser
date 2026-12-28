"""Two-layer edge selections and polygon selection by shared edges."""

from . import ast, measurement_fields as fields
from .expression_heads import HEADS
from .scalar_values import scoped_lookup


def _pair_mode(words):
    if words[0] == "OR":
        return "union"
    if "WITH" in words:
        return "count"
    if "TOUCH" in words:
        return "touch"
    if "COIN" in words or "COINCIDENT" in words:
        return "coincident"
    return "position"


# Keep spelling aliases and negative forms in sync with expression dispatch.
MODES = {" ".join(words): _pair_mode(words) for words, kind in HEADS.items()
         if kind in {"edge", "negative", "with"} and words[-1] == "EDGE"}
COUNT = {"WITH EDGE", "NOT WITH EDGE"}


def parse_with_edge(p, loc, op_name):
    values = []
    constraints = []
    for label in ("a polygon layer", "an edge layer"):
        constraints.extend(fields.bounds(p, (), op_name, numeric=True))
        values.append(fields.argument(p, (), op_name, label, layer=True, keep_next=True))
    constraints.extend(fields.bounds(p, (), op_name, numeric=True))
    return ast.DRCOp(op_name, values, constraints, [], **loc)


def parse_infix_count(p, op, left, loc):
    constraints = fields.bounds(p, (), op, numeric=True)
    right = fields.argument(p, (), op, "an edge layer", layer=True, bp=35, keep_next=True)
    pair = p._finish_node(ast.BinaryOp(op, left, right, **loc), p._expression_start)
    constraints.extend(fields.bounds(p, (), op, numeric=True))
    if constraints:
        return ast.ConstrainedExpr(expr=pair, constraints=constraints, **loc)
    return pair


def check_tail(p, node):
    if isinstance(node, ast.ConstrainedExpr):
        node = node.expr
    op = getattr(node, "op", None)
    if op not in MODES:
        return
    i = p._next_non_newline_index()
    if fields.head(p, i, {"ENDPOINT"}) and not fields.next_field_infix(p, i):
        p._field_error("Unexpected ENDPOINT after " + op, i)
    # A quoted, numeric or grouped layer can open the next infix touch check.
    end = fields.atom_end(p, p.pos)
    if end is not None and MODES.get(" ".join(p._segmenter.expression_head(end)[1])) == "touch":
        return
    fields.no_extra_field(p, op)


def validate_bounds(v, constraints, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    fields.check_measurement_bounds(
        v, constraints, lookup, "semantic.with_edge.count", "Expected a nonnegative integer edge count",
        "semantic.with_edge.interval", integer=True)


def validate_layers(v, node, scope):
    from .offgrid import selection_layer_kind
    mode = MODES[node.op]
    layers = node.operands if isinstance(node, ast.DRCOp) else (node.left, node.right)
    for index, layer in enumerate(layers):
        kind = selection_layer_kind(v, scope, layer)
        if not kind:
            continue
        if mode == "union" and kind != "edge":
            v.error("semantic.or_edge.layer_kind", "OR EDGE requires derived edges", layer)
        elif mode == "count" and index == 1:
            if kind != "edge":
                v.error("semantic.with_edge.layer_kind", "Expected a derived edge layer", layer)
        elif mode == "count" or mode == "position" and index == 1:
            if kind in {"edge", "error"}:
                v.error("semantic.edge_selection.polygon", "Expected an original or polygon layer", layer)
        elif kind == "error":
            v.error("semantic.edge_selection.layer_kind", "Expected an original, polygon or edge layer", layer)
