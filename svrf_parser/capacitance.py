"""Conductor order and the shielding clauses documented with it."""

from . import ast
from .measurement_fields import named_layers
from .name_syntax import ascii_name_key
from .offgrid import layer_type
from .preprocessor_guards import compatible, configuration_rows, coverage
from .tokens import TokenType as T

ORDER = ("CAPACITANCE", "ORDER")
HEADS = {ORDER, ("CAPACITANCE", "INTRINSIC"), ("CAPACITANCE", "CROSSOVER")}


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    order = tuple(words) == ORDER
    args = named_layers(p, command, keys=() if order else ("INSIDE",))
    i = p._next_non_newline_index()
    if not order and p.tokens[i].type == T.IDENT and p.tokens[i].value == "INSIDE":
        of = p._next_non_newline_index(i + 1)
        if p.tokens[of].type == T.IDENT and p.tokens[of].value == "OF":
            p.pos = of + 1
            shields = named_layers(p, command + " INSIDE OF")
            args.append(p._finish_node(ast.GeometryOption("INSIDE OF", shields), i))
    return ast.Directive(words, args, **p._loc(start))


def _key(layer):
    return ascii_name_key(layer.value if isinstance(layer, ast.StringLiteral) else layer.name)


def _groups(node):
    args = node.arguments
    if args and isinstance(args[-1], ast.GeometryOption):
        return args[:-1], args[-1].arguments
    return args, ()


def fields(node):
    for group in _groups(node):
        for layer in group:
            yield "layer", layer


def validate(v, node, scope):
    inputs, shields = _groups(node)
    kind = node.keywords[1]
    if kind != "ORDER":
        crossover = kind == "CROSSOVER"
        if len(inputs) > 2 or (crossover and len(inputs) != 2) or len(shields) > (2 if crossover else 1):
            v.error("semantic.directive.argument_shape", "Invalid number of capacitance layers", node)
    names = set()
    for _, layer in fields(node):
        name = _key(layer)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty conductor name", layer)
            continue
        if kind == "ORDER" and name in names:
            v.error("semantic.capacitance.duplicate_layer", "Repeated layer in CAPACITANCE ORDER", layer)
        names.add(name)
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error("semantic.pex.polygon", "Expected a polygon layer", layer)


def _ordered(kind, inputs, shields):
    if kind == "INTRINSIC":
        return max(inputs) < shields[0]
    if len(shields) == 1:
        return max(inputs) < shields[0] or min(inputs) > shields[0]
    return shields[0] < min(inputs) and max(inputs) < shields[1]


def finish(v, statements):
    orders, calculations, vias = [], [], {}
    enabled, breaks = set(), []

    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain:
            continue
        row = region, len(breaks), node
        if isinstance(node, ast.Connect) and node.via_layer and not node.soft:
            vias.setdefault(ascii_name_key(str(node.via_layer)), []).append(row)
        elif isinstance(node, ast.Directive):
            head = tuple(node.keywords)
            if head == ("DRC", "INCREMENTAL", "CONNECT", "YES") and not node.arguments:
                enabled.add(region)
            elif head == ("DISCONNECT",) and not node.arguments:
                breaks.append(region)
            elif head == ORDER:
                orders.append(row)
            elif head in HEADS:
                calculations.append(row)

    def together(left, right):
        # A disconnect separates rows only where both it and incremental
        # connectivity are guaranteed on the rows' common paths.
        a, start, _ = left
        b, end, _ = right
        if not compatible(a, b):
            return False
        if start == end or not enabled:
            return True
        between = breaks[min(start, end):max(start, end)]
        return coverage(enabled, a, within=b) != 2 or coverage(between, a, within=b) != 2

    for index, row in enumerate(orders):
        node = row[2]
        if any(together(orders[i], row) for i in range(index)):
            v.error("semantic.capacitance.duplicate_order", "Repeated CAPACITANCE ORDER", node)
        ranks = {_key(layer): i for i, layer in enumerate(node.arguments)}
        for layer in node.arguments:
            if any(together(via, row) for via in vias.get(_key(layer), ())):
                v.error("semantic.capacitance.via_layer", "A via is not a conductor in CAPACITANCE ORDER", layer)
        for other in calculations:
            calc = other[2]
            inputs, shields = _groups(calc)
            if not shields or not inputs or not together(other, row):
                continue
            if any(_key(layer) not in ranks for group in (inputs, shields) for layer in group):
                continue
            if not _ordered(calc.keywords[1], [ranks[_key(x)] for x in inputs], [ranks[_key(x)] for x in shields]):
                v.error("semantic.capacitance.shield_order", "Shield conflicts with CAPACITANCE ORDER", calc.arguments[-1])
