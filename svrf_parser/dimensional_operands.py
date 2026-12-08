"""Operand delimiters select output edges on dimensional checks."""

from . import ast

OPS = frozenset({"INT", "EXT", "ENC"})


def implicit_layer(node):
    while isinstance(node, ast.ConstrainedExpr):
        node = node.expr
    return (isinstance(node, ast.DRCOp) or isinstance(node, (ast.UnaryOp, ast.BinaryOp))
            and node.op != "BY" and "A" <= node.op[:1] <= "Z")


def output_kind(node):
    if not node.constraints or not 1 <= len(node.operands) <= 2 or node.op == "ENC" and len(node.operands) != 2:
        return None
    directed = sum(isinstance(x, ast.EdgeDirectedLayer) for x in node.operands)
    if directed and any(implicit_layer(x.layer if isinstance(x, ast.EdgeDirectedLayer) else x) for x in node.operands):
        return None
    if any(not isinstance(m, str) or m not in {"OPPOSITE", "SINGULAR", "REGION", "REGION EXTENTS", "CENTERLINE"}
           for m in node.modifiers):
        return None
    region = any(m.startswith("REGION") for m in node.modifiers)
    if directed > 1 or directed and region or "CENTERLINE" in node.modifiers and not region:
        return None
    return "polygon" if region else "edge" if directed else "error"


def read(p, *, dimensional=False):
    start = p.pos
    opening = p._advance()
    close = "]" if opening.raw == "[" else ")"
    i = p._next_non_newline_index()
    if not p._can_start_expression_token(p.tokens[i]) or p._field_definition(i):
        p._field_error("Edge selector requires a layer", i)
    layer = p._parse_group_contents(close, p._loc(p.tokens[i]), directed=True)
    if dimensional and close == ")" and implicit_layer(layer):
        return p._finish_node(layer, start)
    mode = "positive" if close == "]" else "negative"
    return p._finish_node(ast.EdgeDirectedLayer(mode, layer), start)


def validate(v, node):
    seen = False
    for operand in node.operands:
        if isinstance(operand, ast.EdgeDirectedLayer):
            if seen:
                v.error("semantic.dimensional.multiple_edge_outputs",
                        "Only one input layer may select output edges", operand)
            seen = True
    if seen:
        for operand in node.operands:
            if implicit_layer(operand.layer if isinstance(operand, ast.EdgeDirectedLayer) else operand):
                v.error("semantic.dimensional.implicit_edge_input",
                        "Edge-directed dimensional checks cannot use implicit layer definitions", operand)
