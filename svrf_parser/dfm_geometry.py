"""Static checks for DFM shape inputs and dimension fields."""

from . import ast
from .numeric_expression import integral_operand
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup

OPS = frozenset({
    "DFM CIRCLE ANALYZE", "DFM CIRCLE GENERATE", "DFM STADIUM ANALYZE", "DFM TEARDROP ANALYZE",
    "DFM JOGCLEAN", "DFM TRANSFORM", "DFM STRIPE", "DFM SEGMENT", "DFM CLASSIFY", "DFM DENSITY",
})


def fact_fields(op):
    if op.op != "DFM CLASSIFY":
        for i, x in enumerate(op.operands):
            yield ("layer" if i == 0 or op.op == "DFM DENSITY" else "scalar"), x
    for option in op.modifiers:
        if isinstance(option, ast.DensityDimensions):
            for x in option.values:
                yield "scalar", x
        elif not isinstance(option, ast.GeometryOption):
            continue
        elif option.kind == "DISTRIBUTE":
            for x in option.arguments:
                yield "scalar", x
        elif op.op == "DFM TRANSFORM" and option.kind == "INPLACE":
            for mode in option.arguments:
                if isinstance(mode, ast.GeometryOption) and mode.kind == "CLUSTER":
                    yield "layer", mode.arguments[0]
        elif option.kind == "PROPERTY":
            for child in option.arguments:
                if isinstance(child, ast.GeometryOption):
                    yield "scalar", child.arguments[0]


def validate(v, op, scope):
    number = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    kind = layer_lookup(v, scope)
    for role, x in fact_fields(op):
        if role != "layer":
            continue
        # SEGMENT preserves parentheses as the alternate-output selector.
        if op.op == "DFM SEGMENT" and isinstance(x, ast.ConstrainedExpr):
            x = x.expr
        known = kind(x)
        if op.op == "DFM SEGMENT":
            if known in {"polygon", "error"}:
                v.error("semantic.dfm_segment.layer_kind", "DFM SEGMENT requires an edge layer", x)
        elif known in {"edge", "error"}:
            v.error("semantic.dfm_geometry.layer_kind", op.op + " requires a polygon layer", x)

    def value(x, *, require_finite=False):
        return constant_number(x, lookup=number, on_error=v.error, require_finite=require_finite)

    if op.op == "DFM CIRCLE GENERATE":
        x = op.operands[1]
        n = value(x, require_finite=True)
        if n is not None and (n <= 0 or not n.is_integer() or not integral_operand(x, number)):
            v.error("semantic.dfm_circle.vertices", "Expected a positive integer vertex count", x)
    if op.op == "DFM SEGMENT":
        for x in op.operands[1:]:
            n = value(x)
            if n is not None and n < 0:
                v.error("semantic.dfm_segment.range", "Segment counts and lengths must be nonnegative", x)
    for option in op.modifiers:
        if isinstance(option, ast.DensityDimensions):
            for x in option.values:
                n = value(x)
                if n is not None and n <= 0:
                    v.error("semantic.dfm_density.dimension", "Window and step dimensions must be positive", x)
        elif not isinstance(option, ast.GeometryOption):
            continue
        elif option.kind == "DISTRIBUTE":
            x, = option.arguments
            n = value(x, require_finite=True)
            if n is not None and (n not in range(7) or (op.op == "DFM SEGMENT" and n == 1)
                                  or not integral_operand(x, number)):
                v.error("semantic.dfm_geometry.distribute", "Invalid distribution mode for " + op.op, x)
        elif op.op == "DFM CLASSIFY" and option.kind == "PROPERTY":
            for child in option.arguments:
                if isinstance(child, ast.GeometryOption):
                    x, = child.arguments
                    n = value(x)
                    if n is not None and n < 0:
                        v.error("semantic.dfm_classify.tolerance", "A property tolerance cannot be negative", x)
