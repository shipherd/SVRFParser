"""Return count and distance limits for PEX inductance extraction."""

from . import ast, directive_scalars
from .numeric_expression import integral_operand
from .scalar_values import constant_number, scoped_lookup


MAX_RETURNS = ("PEX", "INDUCTANCE", "MAX", "RETURNS")
MINLENGTH = ("PEX", "INDUCTANCE", "MINLENGTH")
RANGE = ("PEX", "INDUCTANCE", "RANGE")
HEADS = {MAX_RETURNS, MINLENGTH, RANGE}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = directive_scalars.peek(p)
    if not directive_scalars.boundary(p, i, field=True):
        command = " ".join(words)
        args.append(directive_scalars.read(p, i, command, "a numeric value"))
        i = directive_scalars.peek(p)
        if not directive_scalars.boundary(p, i):
            directive_scalars.issue(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a numeric inductance limit", node)
        return
    field, = node.arguments
    v._validate_value(field, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    count = tuple(node.keywords) == MAX_RETURNS
    value = constant_number(field, lookup=lookup, on_error=v.error, require_finite=count)
    if value is None:
        return
    if count:
        if value <= 0 or not value.is_integer() or not integral_operand(field, lookup):
            v.error("semantic.directive.invalid_value", "Expected a positive integer return count", field)
    elif value < 0:
        v.error("semantic.directive.invalid_value", "Expected a nonnegative distance", field)
