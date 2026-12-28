"""Source-ordered numeric facts for validation."""

from . import ast
from .numeric_expression import (AT_ONE, FUNCTIONS, BoundaryNumber, RoundedFraction, constant_number,
                                 integral_operand, integral_literal, unit_sides)
from .preprocessor_guards import compatible, coverage


def remember_fact(facts, name, value, scope, guards):
    region = guards.resolve(scope.branch_path)
    if region is not None:
        facts.setdefault((name, scope.lexical_owners), []).append((region, value))


def variable_value(rhs, prior=None, on_error=None):
    def operand(ref):
        return prior(ref) if isinstance(ref, ast.LayerRef) and prior is not None else None
    value = constant_number(rhs, lookup=operand, on_error=on_error)
    if value is not None and abs(value) == 1:
        sides = unit_sides(rhs, prior)
        if sides == AT_ONE:
            return float(value)
        return (BoundaryNumber if 0 in sides else RoundedFraction)(value, sides)
    if value is not None and value.is_integer() and not integral_operand(rhs, prior):
        return RoundedFraction(value)
    return value


def remember_variable(v, n, scope):
    name = n.name.upper()
    contexts = v.expression_contexts
    tracked = contexts and (contexts.needs_selection_layer_kinds or name in contexts.scalar_bound_names)
    rhs = n.values[0] if not n.environment and len(n.values) == 1 else None
    math_call = isinstance(rhs, ast.FuncCall) and rhs.name.upper() in FUNCTIONS
    if not tracked and not math_call:
        return
    value = None
    guards = v.symbol_table.guards
    if isinstance(rhs, ast.NumberLiteral):
        value = variable_value(rhs)
    elif rhs is not None and not isinstance(rhs, ast.StringLiteral):
        prior = scoped_lookup(v.scalar_values, scope, guards)
        value = variable_value(rhs, prior, on_error=v.error if math_call else None)
    if tracked:
        remember_fact(v.scalar_values, name, value, scope, guards)
        if name in contexts.depth_names:
            nonscalar = not n.environment and (len(n.values) != 1 or isinstance(rhs, ast.StringLiteral))
            remember_fact(v.depth_shapes, name, nonscalar, scope, guards)
        if contexts.needs_selection_layer_kinds:
            kind = numeric_layer_kind(rhs, value) if value is not None else None
            remember_fact(v.selection_layer_kinds, name, kind, scope, guards)


def numeric_layer_kind(expr, value):
    # An arithmetic input may designate a physical layer number, never a derived layer.
    if isinstance(value, RoundedFraction) or not integral_literal(expr):
        return "invalid"
    return "original" if value is None or 0 <= value <= 1048575 and value.is_integer() else "invalid"


def shadow_property_terminals(v, scope, names):
    contexts = v.expression_contexts
    if contexts is None:
        return
    for terminal in names:
        name = terminal.upper()
        if contexts.needs_selection_layer_kinds:
            remember_fact(v.selection_layer_kinds, name, None, scope, v.symbol_table.guards)
        for used, facts in ((contexts.scalar_bound_names, v.scalar_values),
                            (contexts.grid_layer_names, v.grid_layer_kinds)):
            if name in used:
                remember_fact(facts, name, None, scope, v.symbol_table.guards)


def scoped_lookup(facts, scope, guards, *, query=None, resolve=None, combine=None):
    """Resolve fully covered prior facts, requiring agreement unless a join is supplied."""
    if query is None:
        query = guards.resolve(scope.branch_path)
    def lookup(node):
        name = (node.name if isinstance(node, (ast.LayerRef, ast.TraceName)) else node.value).upper()
        if query is None or scope.macro_owner and name in scope.macro_owner.params:
            return None
        for depth in range(len(scope.lexical_owners), -1, -1):
            rows = facts.get((name, scope.lexical_owners[:depth]), ())
            if not rows:
                continue
            active = [(r,x) for r,x in rows if compatible(r,query)]
            if active:
                values = {resolve(x,r,query) if resolve else x for r,x in active}
                if (len(values) == 1 or combine and None not in values) and coverage({r for r,_ in active}, query) == 2:
                    result = values.pop() if len(values)==1 else combine(values)
                    if (len(active) > 1 and isinstance(result, float) and abs(result) == 1
                            and any(isinstance(x, BoundaryNumber) for _, x in active)):
                        sides = frozenset().union(*(getattr(x, "sides", AT_ONE) for _, x in active))
                        return (BoundaryNumber if 0 in sides else RoundedFraction)(result, sides)
                    # Equal floats can come from different decimal spellings.
                    # Reject a reference only if every covering branch agrees.
                    if isinstance(result, RoundedFraction) and any(
                            not isinstance(x, RoundedFraction) for _, x in active):
                        return float(result)
                    return result
                return None
        return None
    return lookup
