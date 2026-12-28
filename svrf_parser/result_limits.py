"""Global and operation-specific static result counts."""

from . import ast
from .measurement_fields import argument, head, no_extra_field
from .numeric_expression import integral_operand
from .result_limit_schema import LIMITS, VERTEX
from .scalar_values import constant_number, scoped_lookup

DRC_HEADS = frozenset(k for k, spec in LIMITS.items() if spec.scope == "drc_map")
GLOBAL_HEADS = frozenset(k for k, spec in LIMITS.items() if spec.scope in {"deck", "drc_map"})
HEADS = frozenset(LIMITS)
_FLAGS = {"ALL", "ESTIMATE"}
ALL = object()
UNKNOWN = object()


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        if head(p, i, _FLAGS):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        else:
            value = argument(p, _FLAGS, " ".join(words), "a limit", optional=True, numeric=True, keep_next=True)
            if value is None:
                break
            args.append(value)
    no_extra_field(p, " ".join(words))
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def value_field(node):
    args = node.arguments
    if LIMITS[tuple(node.keywords)].estimate and args and isinstance(args[0], ast.GeometryOption) and args[0].kind == "ESTIMATE":
        args = args[1:]
    return args[0] if len(args) == 1 and (not isinstance(args[0], ast.GeometryOption) or args[0].kind == "ALL") else None


def count_value(v, field, floor):
    if field is None:
        return UNKNOWN
    if isinstance(field, ast.GeometryOption):
        return ALL
    if isinstance(field, ast.NumberLiteral) and type(field.value) is int:
        return field.value if floor <= field.value <= 2**64 else UNKNOWN
    x = v.output_numbers.get(id(field))
    return int(x) if x is not None and x.is_integer() and floor <= x < 2**53 else UNKNOWN


def validate(v, node, scope):
    field = value_field(node)
    if field is None:
        code = "argument_shape" if node.arguments else "missing_argument"
        v.error("semantic.directive." + code, "Expected one maximum count or ALL", node)
    elif not isinstance(field, ast.GeometryOption):
        v._validate_value(field, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(field, lookup=lookup, on_error=v.error, require_finite=True)
        floor = LIMITS[tuple(node.keywords)].minimum
        if x is not None and (not x.is_integer() or x < floor or not integral_operand(field, lookup)):
            v.error("semantic.directive.invalid_value", "Invalid maximum count", field)
            x = None
        v.output_numbers[id(field)] = x
