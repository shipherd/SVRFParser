"""Independent numeric magnifications for density and net area ratio reports."""

from . import ast, directive_scalars
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup


DENSITY = ("DRC", "MAGNIFY", "DENSITY")
NAR = ("DRC", "MAGNIFY", "NAR")
HEADS = {DENSITY, NAR}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = directive_scalars.peek(p)
    if not directive_scalars.boundary(p, i, field=True):
        command = " ".join(words)
        args.append(directive_scalars.read(p, i, command, "a numeric magnification"))
        i = directive_scalars.peek(p)
        if not directive_scalars.boundary(p, i):
            directive_scalars.issue(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for value in node.arguments:
        yield "scalar", value


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a numeric magnification", node)
        return
    value, = node.arguments
    v._validate_value(value, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    x = constant_number(value, lookup=lookup, on_error=v.error)
    literal = value
    while isinstance(literal, ast.UnaryOp) and literal.op in {"+", "-"}:
        literal = literal.operand
    if (x is None and isinstance(literal, ast.NumberLiteral)) or (x is not None and x <= 0):
        v.error("semantic.directive.invalid_value", "Expected a positive magnification", value)


def finish(v, statements):
    seen = {head: set() for head in HEADS}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        previous = seen[tuple(node.keywords)]
        level = coverage(previous, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.results.duplicate", "Repeated " + " ".join(node.keywords), node)
        previous.add(region)
