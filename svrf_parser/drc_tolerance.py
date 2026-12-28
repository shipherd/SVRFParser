"""Numeric DRC tolerances and independently scoped factor settings."""

from . import ast
from .preprocessor_guards import compatible, configuration_rows, coverage, guaranteed, split_query
from .scalar_values import constant_number, scoped_lookup


_DOMAINS = {
    "angle": (lambda x: 0 <= x <= 180, "Expected an angle from 0 to 180 degrees"),
    "distance": (lambda x: x >= 0, "Expected a nonnegative distance"),
    "factor": (lambda x: x > 0, "Expected a positive tolerance factor"),
    "ratio": (lambda x: 0 <= x < 1, "Expected a tolerance in [0, 1)"),
}


def _always_invalid(v, scope, value, region, valid):
    # Refine a disagreement on one variable at a time, keeping references
    # correlated. An unknown operand or an unfinished proof is not an error.
    pending = [region]
    splits = 0
    while pending:
        query = pending.pop()
        numeric = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards, query=query)
        pivot = None

        def lookup(ref):
            nonlocal pivot
            x = numeric(ref)
            if x is None:
                for owner, _ in reversed(v.scalar_values.get((ref.name.upper(), ()), ())):
                    if compatible(owner, query) and not guaranteed(owner, query):
                        pivot = owner
                        break
            return x

        x = constant_number(value, lookup=lookup)
        if x is not None:
            if valid(x):
                return False
        elif pivot is None or splits == 8:
            return False
        else:
            pending.extend(split_query(query, pivot))
            splits += 1
    return True


def validate(v, node, scope, domain):
    guards = v.symbol_table.guards
    region = guards.resolve(scope.branch_path)
    if region is None or len(node.arguments) != 1:
        return
    if domain in {"factor", "ratio"}:
        v.single_settings[id(node)] = " ".join(node.keywords)

    value, = node.arguments
    numeric = scoped_lookup(v.scalar_values, scope, guards)
    valid, message = _DOMAINS[domain]
    before = len(v.diagnostics)
    x = constant_number(value, lookup=numeric, on_error=v.error)
    if x is None:
        if len(v.diagnostics) != before or scope.lexical_owners:
            return
        if not _always_invalid(v, scope, value, region, valid):
            v.tolerance_uses.add(id(node))
            return
    elif valid(x):
        return
    v.error("semantic.drc_tolerance." + domain, message, value)


def finish(v, statements):
    if not v.tolerance_uses:
        return
    shapes = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.VariableDef):
            # An environment binding or a single quoted value has unknown magnitude.
            nonscalar = certain and not node.environment and len(node.values) != 1
            shapes.setdefault(node.name.upper(), []).append((region, nonscalar))
        elif certain and id(node) in v.tolerance_uses:
            for ref in node.arguments[0].walk():
                if not isinstance(ref, ast.LayerRef):
                    continue
                rows = shapes.get(ref.name.upper(), ())
                if any(not bad and compatible(owner, region) for owner, bad in rows):
                    continue
                if coverage({owner for owner, bad in rows if bad}, region) == 2:
                    v.error("semantic.drc_tolerance.arity", "Expected one numeric tolerance value", ref)
