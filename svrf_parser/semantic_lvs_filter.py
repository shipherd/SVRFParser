"""Statement-local validation for LVS device filters."""

from . import ast
from .name_syntax import ascii_name_key
from .scalar_values import constant_number, scoped_lookup


def _key(name, sensitive=False):
    text = name.value if isinstance(name, ast.StringLiteral) else name.name
    return text if sensitive else ascii_name_key(text)


def _shorts(node):
    return [arg for arg in node.arguments if isinstance(arg, ast.GeometryOption) and arg.kind == "SHORT"]


def short_signature(node, *, names=False):
    """Keep group boundaries, but ignore the order of groups and their pins."""
    groups = _shorts(node)
    if not groups:
        return None
    if len(groups) == 1 and not groups[0].arguments:
        return ()
    keys = (tuple(sorted(_key(pin, names) for pin in group.arguments)) for group in groups)
    return tuple(sorted(keys))


def _check_shorts(v, groups, names):
    seen = set()
    for i, group in enumerate(groups):
        pins = group.arguments
        if i and (not pins or not groups[0].arguments):
            v.error("semantic.lvs_filter.short_count", "A bare SHORT must be the only SHORT group", group)
        elif i == 4:
            v.error("semantic.lvs_filter.short_count", "LVS FILTER allows at most four SHORT groups", group)
        if len(pins) == 1:
            v.error("semantic.lvs_filter.short_size", "A named SHORT group requires at least two pins", group)
        for pin in pins:
            key = _key(pin, names)
            if key in seen:
                v.error("semantic.lvs_filter.duplicate_pin", "Repeated SHORT pin", pin)
            seen.add(key)


def _check_interval(v, first, second, scope):
    low, high = (second, first) if first.op in {"<", "<="} else (first, second)
    if low.op not in {">", ">="} or high.op not in {"<", "<="}:
        v.error("semantic.lvs_filter.interval", "Expected one lower and one upper bound", second)
        return
    if isinstance(low.value, ast.StringLiteral) != isinstance(high.value, ast.StringLiteral):
        v.error("semantic.lvs_filter.interval", "Filter bounds must both be numbers or both be strings", second)
        return
    if isinstance(low.value, ast.StringLiteral):
        a, b = _key(low.value), _key(high.value)
    else:
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        a = constant_number(low.value, lookup=lookup)
        b = constant_number(high.value, lookup=lookup)
    if a is not None and b is not None and a >= b:
        v.error("semantic.lvs_filter.interval", "The lower filter bound must be less than the upper bound", second)


def _check_property(v, prop, scope):
    if prop.parameter is not None:
        if _key(prop.parameter) not in {"W", "C", "L", "A", "R", "P"}:
            v.error("semantic.lvs_filter.spice_parameter", "Invalid filter SPICE parameter", prop.parameter)
        for bound in prop.constraints:
            if isinstance(bound.value, ast.StringLiteral):
                v.error("semantic.lvs_filter.spice_value", "A SPICE parameter requires numeric bounds", bound.value)
                break
    if len(prop.constraints) == 2:
        _check_interval(v, *prop.constraints, scope)


def validate(v, node, scope, *, names=False):
    for arg in node.arguments:
        if isinstance(arg, ast.FilterProperty):
            _check_property(v, arg, scope)
        elif isinstance(arg, ast.GeometryOption) and arg.kind == "PROPERTY":
            for prop in arg.arguments:
                _check_property(v, prop, scope)
    _check_shorts(v, _shorts(node), names)
