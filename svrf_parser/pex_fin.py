"""Fin layers and tagged groups of physically equivalent layers."""

from . import ast, pex_layer_map
from .layer_fields import boundary, issue, operand
from .preprocessor_guards import configuration_rows, coverage
from .semantic_original_layers import validate_original_operand


FIN = ("PEX", "FIN")
ELAYER = ("PEX", "ELAYER")
HEADS = {FIN, ELAYER}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    elayer = tuple(words) == ELAYER
    args = []
    while True:
        i = p._next_non_newline_index()
        if boundary(p, i):
            break
        args.append(operand(p, i, elayer and not args))
    if elayer and 0 < len(args) < 3:
        issue(p, i, "Expected at least two layers after the ELAYER tag")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    elayer = tuple(node.keywords) == ELAYER
    for i, arg in enumerate(node.arguments):
        yield ("literal" if elayer and i == 0 else "layer"), arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    for role, arg in fields(node):
        if isinstance(arg, ast.NumberLiteral):
            validate_original_operand(v, arg, scope, " ".join(node.keywords), "semantic.pex.")
            continue
        name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)


def finish(v, statements):
    maps, possible, groups = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words in pex_layer_map.HEADS:
            (maps if certain else possible).add(region)
        elif words == ELAYER and node.arguments:
            groups.append((node, region, certain))
    for node, region, certain in groups:
        level = coverage(maps, region)
        if level or coverage(possible, region):
            report = v.error if certain and level == 2 else v.warning
            report("semantic.pex.elayer_conflict", "PEX ELAYER conflicts with PEX MAP", node)
