"""Connectivity lost at incremental CONNECT block boundaries."""

from . import ast
from .name_syntax import connect_layer_key, layer_operand_key
from .preprocessor_guards import compatible, configuration_rows, coverage, coverage_excluding, guaranteed, split_query
from .semantic_connect_layers import ConnectivityLayers


def _operations(node, region, guards):
    if isinstance(node, ast.RuleCheckBlock):
        for item, owner, certain in configuration_rows(node.body, guards, region):
            if certain:
                yield from _operations(item, owner, guards)
    elif isinstance(node, (ast.Expression, ast.LayerAssignment)):
        for op in node.walk():
            if isinstance(op, ast.DRCOp) and op.op == "NET AREA" and len(op.operands) == 1:
                site = op.operands[0]
                key = layer_operand_key(site)
                if key is not None:
                    yield site, key, region


def _inputs(node):
    for i, value in enumerate(node.layers):
        yield connect_layer_key(value, node.layer_site(i))
    if node.via_layer is not None:
        yield connect_layer_key(node.via_layer, node.via_site())


def _project(root, definitions, changes, query):
    layers = ConnectivityLayers(root)
    for node, owner in definitions:
        if not compatible(owner, query):
            continue
        if isinstance(node, ast.LayerDef):
            layers.alias(node, root)
        else:
            layers.copies.assignment(node, root)
    layers.prepare(())
    return layers, [(owner, None if keys is None else frozenset(map(layers.find, keys)))
                    for owner, keys in changes]


def _lost(projection, end, key, query):
    # In reverse order we need a CONNECT, then a DISCONNECT, then a donor.
    # A trailing DISCONNECT does not start a new zone. A newer donor wins.
    layers, changes = projection
    target = layers.find(key)
    started = reset = False
    for i in range(end - 1, -1, -1):
        owner, inputs = changes[i]
        if not compatible(owner, query):
            continue
        if inputs is None:
            if not started or reset:
                continue
            if not guaranteed(owner, query):
                return False, owner
            reset = True
        else:
            match = target in inputs
            if started and not match and (reset or None not in inputs):
                continue
            if not guaranteed(owner, query):
                return False, owner
            if match:
                return reset, None
            if not reset and None in inputs:
                return False, None  # A dynamic input could reconnect the layer.
            started = True
    return False, None


def check_disconnects(validator, statements, guards, mode, opaque):
    # Keep expansion order, not file offsets: an included block may start at zero.
    definitions, changes, uses = [], [], []
    resets = {node for nodes in mode.disconnects.values() for node in nodes}
    pending = started = False
    for node, region, certain in configuration_rows(statements, guards):
        if not certain:
            continue
        if isinstance(node, ast.LayerDef) and len(node.numbers) == 1:
            definitions.append((node, region))
        elif (isinstance(node, ast.LayerAssignment) and isinstance(node.expression, ast.UnaryOp)
              and node.expression.op == "COPY"):
            definitions.append((node, region))
        if node in resets:
            pending = True
            changes.append((region, None))
        elif isinstance(node, ast.Connect) and not node.soft:
            started |= pending
            changes.append((region, tuple(_inputs(node))))
        elif started:
            for site, key, owner in _operations(node, region, guards):
                uses.append((site, key, owner, len(changes)))
    if not uses:
        return

    blocked = mode.outside | set(opaque)
    choices = tuple(dict.fromkeys(r for _, r in reversed(definitions) if r is not guards.root))
    base = None if choices else _project(guards.root, definitions, changes, guards.root)

    def status(key, end, query, budget, depth=0, projection=base):
        enabled = coverage_excluding(mode.enabled, blocked, query)
        if not enabled:
            return 0
        pivot = None
        if projection is None:
            pivot = next((r for r in choices if compatible(r, query) and not guaranteed(r, query)), None)
            if pivot is None:
                projection = _project(guards.root, definitions, changes, query)
        if pivot is None:
            lost, pivot = _lost(projection, end, key, query)
            if pivot is None:
                if not lost:
                    return 0
                return 1 if coverage(mode.uncertain, query) else enabled
        if depth == 32 or not budget[0]:
            return 0
        budget[0] -= 1
        a, b = split_query(query, pivot)
        left = status(key, end, a, budget, depth + 1, projection)
        return left if left == 1 or status(key, end, b, budget, depth + 1, projection) == left else 1

    for site, key, owner, end in uses:
        level = status(key, end, owner, [128])
        if level == 2:
            validator.error("semantic.connect.lost_connectivity",
                            "NET AREA layer was not reconnected after DISCONNECT", site)
        elif level == 1:
            validator.warning("semantic.connect.conditional_lost_connectivity",
                              "NET AREA layer may have lost connectivity after DISCONNECT", site)
