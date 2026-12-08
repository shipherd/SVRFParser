"""Prefix and postfix SIZE share one grammar and one set of static checks."""

from copy import copy

from . import ast, polygon_merge_state
from .database_units import off_database_grid
from .exceptions import ParseError
from .measurement_fields import argument, head, phrase
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

_FIELDS = {"BY", "OVERLAP", "OVERUNDER", "UNDEROVER", "INSIDE", "OUTSIDE",
           "STEP", "TRUNCATE", "MAXANGLE", "BEVEL", "ALLOW"}
_MODES = {"OVERLAP", "OVERUNDER", "UNDEROVER", "INSIDE", "OUTSIDE"}


def parse_size(p, loc, left=None):
    layer, distance = left, None
    mods, seen, previous = [], set(), None
    while True:
        i = p._next_non_newline_index()
        if not head(p, i, _FIELDS):
            if layer is not None:
                break
            layer = argument(p, _FIELDS, "SIZE", "an input layer", layer=True)
            previous = None
            continue
        key = p.tokens[i].value
        after = p._next_non_newline_index(i+1)
        if key in {"INSIDE", "OUTSIDE"} and not head(p, after, {"OF"}):
            break  # An infix layer operation outside this SIZE.
        if key=="BY" and not head(p, after, {"POLYGON"}):
            if distance is not None:
                break  # For example the enclosing MAGNIFY still needs BY.
            p.pos = i+1
            distance = argument(p, _FIELDS, "SIZE BY", "a distance", numeric=True)
            previous = None
            continue
        if key=="OVERLAP" and not head(p, after, {"ONLY"}) and i != p.pos:
            break
        if key in seen or key in _MODES and seen & _MODES:
            p._field_error("Repeated or conflicting SIZE option: " + key, i)
        seen.add(key)
        p.pos = i+1
        if key in {"INSIDE", "OUTSIDE"}:
            phrase(p, ("OF",), key)
            kind = key+" OF"
            region = argument(p, _FIELDS, kind, "a restriction layer", layer=True)
            step = None
            if p._take_field_token(T.IDENT, "STEP"):
                step = argument(p, _FIELDS, "SIZE STEP", "a step value", numeric=True)
            mods.append(p._finish_node(ast.SizeRestriction(kind, region, step), i))
        elif key=="STEP":
            p._field_error("SIZE STEP requires an INSIDE OF or OUTSIDE OF layer", i)
        elif key in {"UNDEROVER", "OVERUNDER"}:
            mods.append(key)
        else:
            kind, args = key, []
            if key=="OVERLAP":
                phrase(p, ("ONLY",), key)
                kind = "OVERLAP ONLY"
            elif key=="BY":
                p.pos = after+1
                kind = "BY POLYGON"
            elif key=="ALLOW":
                if previous!="BEVEL" or p.tokens[after].type!=T.NUMBER or p.tokens[after].raw!="45":
                    p._field_error("Expected ALLOW 45 after SIZE BEVEL", i)
                p.pos = after+1
                kind = "ALLOW 45"
            else:
                if key=="MAXANGLE" and previous!="TRUNCATE":
                    p._field_error("SIZE MAXANGLE requires TRUNCATE", i)
                args.append(argument(p, _FIELDS, "SIZE "+key, "a numeric value", numeric=True))
            mods.append(p._finish_node(ast.GeometryOption(kind, args), i))
        previous = key
    if layer is None:
        p._field_error("SIZE requires an input layer", i)
    if distance is None:
        p._field_error("SIZE requires BY", i)
    return ast.DRCOp("SIZE", [layer], [], [("BY", distance), *mods], **loc)


def reject_extra_by(p):
    i = p.pos
    p._advance()
    argument(p, _FIELDS, "SIZE BY", "", optional=True, numeric=True)
    p._field_error("A second SIZE BY must be BY POLYGON", i)


def postfix_across_newline(p, left, i):
    # SIZE BY d can instead begin a new, complete prefix operation with a later input.
    if getattr(p, "_size_probe", False) or not head(p, p._next_non_newline_index(i+1), {"BY"}):
        return False
    probe = copy(p)
    probe.pos, probe.strict, probe._size_probe = i+1, True, True
    probe.warnings, probe._macro_arities = [], p._macro_arities.copy()
    try:
        parse_size(probe, {}, left)
    except ParseError:
        return False
    j = probe._next_non_newline_index()
    t = probe.tokens[j]
    return (not (t.type in {T.IDENT, T.NUMBER, T.STRING} or t.raw in {"(", "$"})
            or probe._field_definition(j)
            or j != probe.pos and t.type == T.IDENT and probe._field_starts_statement(j))


def fact_fields(node):
    for layer in node.operands:
        yield "layer", layer
    for m in node.modifiers:
        if isinstance(m, tuple) and m[0] == "BY":
            yield "scalar", m[1]
        elif isinstance(m, ast.SizeRestriction):
            yield "layer", m.layer
            if m.step is not None:
                yield "scalar", m.step
        elif isinstance(m, ast.GeometryOption):
            for arg in m.arguments:
                yield "scalar", arg


def validate_size(v, node, scope):
    guards = v.symbol_table.guards
    lookup = scoped_lookup(v.scalar_values, scope, guards)
    scale = v.database_units.at(guards.resolve(scope.branch_path)) if v.database_units else None
    kind = layer_lookup(v, scope)
    def polygon_layer(layer):
        base = kind(layer)
        if base in {"edge", "error"}:
            v.error("semantic.size.layer_kind", "SIZE requires a polygon layer", layer)
        elif base == "polygon" and v.preservation and polygon_merge_state.preserving_kind(v,scope,layer):
            v.error("semantic.size.preserving_input", "SIZE requires ordinary polygons; convert the preserving layer with REGION", layer)
    if node.operands:
        polygon_layer(node.operands[0])
    distance, mode, bevel, angle, polygon = None, None, None, None, None
    for m in node.modifiers:
        if isinstance(m, tuple) and m[0]=="BY":
            distance = m[1]
        elif isinstance(m, ast.SizeRestriction):
            mode = m.kind
            polygon_layer(m.layer)
            n = constant_number(m.step, lookup=lookup, on_error=v.error) if m.step is not None else None
            if n is not None and n<=0:
                v.error("semantic.size.step", "SIZE STEP must be positive", m.step)
            elif n is not None and off_database_grid(n, scale):
                v.error("semantic.size.precision", "Distance must be integral in database units", m.step)
        elif isinstance(m, str) and m in {"OVERUNDER","UNDEROVER"}:
            mode = m
        elif isinstance(m, ast.GeometryOption):
            value = m.arguments[0] if m.arguments else None
            n = constant_number(value, lookup=lookup, on_error=v.error) if value is not None else None
            if m.kind=="TRUNCATE" and n is not None and n<0:
                v.error("semantic.size.truncate", "SIZE TRUNCATE must be nonnegative", value)
            elif m.kind=="MAXANGLE":
                angle = m
                if n is not None and not 90<=n<=135:
                    v.error("semantic.size.maxangle", "SIZE MAXANGLE must be between 90 and 135", value)
            elif m.kind=="BEVEL":
                bevel = m
                if n is not None and (n<1 or not n.is_integer()):
                    v.error("semantic.size.bevel", "SIZE BEVEL must be a positive integer", value)
            elif m.kind=="OVERLAP ONLY":
                mode = m.kind
            elif m.kind=="BY POLYGON":
                polygon = m
    n = constant_number(distance, lookup=lookup, on_error=v.error) if distance is not None else None
    if (mode or bevel) and n is not None and n<=0:
        v.error("semantic.size.distance", "This SIZE option requires a positive BY distance", distance)
    elif n is not None and off_database_grid(n, scale):
        v.error("semantic.size.precision", "Distance must be integral in database units", distance)
    if bevel and (angle or mode in {"OVERUNDER","UNDEROVER","OVERLAP ONLY"}):
        v.error("semantic.size.bevel_conflict", "SIZE BEVEL conflicts with the selected mode or MAXANGLE", bevel)
    if polygon and mode in {"OVERLAP ONLY","INSIDE OF","OUTSIDE OF"}:
        v.error("semantic.size.polygon_conflict", "SIZE BY POLYGON conflicts with the selected mode", polygon)
