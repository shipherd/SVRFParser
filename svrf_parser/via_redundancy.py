"""Via redundancy selections, count intervals and named specification references."""

from collections import defaultdict

from . import ast
from .measurement_fields import argument, bounds, check_interval, head
from .preprocessor_guards import coverage
from .scalar_values import constant_number, scoped_lookup

BASE = "DFM REDUNDANT VIAS"
NON = "DFM NON REDUNDANT VIAS"
COUNT = BASE + " COUNT"
OPS = {BASE, NON, COUNT}
_MODES = {"FLAT", "HIERARCHICAL"}
_PROPERTIES = {"RGID", "RGFS", "RGLS", "PRGID", "PRGFS"}
_FIELDS = _MODES | _PROPERTIES | {"QUANTIFY"}
_REPORT = {"RDB"}


def _field(p, choices):
    i = p._next_non_newline_index()
    if head(p, i, choices) and (i == p.pos or not p._segmenter.starts_infix_line(i)):
        return i
    return None


def _name(p, choices, label, *, path=False):
    i = p._next_non_newline_index()
    value = None if head(p, i, choices) else p._literal_field(path=path)
    if not value:
        p._field_error(label, i)
    return p._finish_node(ast.StringLiteral(str(value)), i)


def parse(p, op, loc):
    i = p._next_non_newline_index()
    options = []
    if op == BASE and head(p, i, {"COUNT"}):
        p.pos = i + 1
        spec = _name(p, _REPORT, "Expected a via count specification name")
        limits = bounds(p, _REPORT, COUNT)
        if not limits:
            p._field_error("DFM REDUNDANT VIAS COUNT requires a count constraint")
        while (i := _field(p, _REPORT)) is not None:
            p.pos = i + 1
            name = _name(p, _REPORT, "RDB requires a filename", path=True)
            options.append(p._finish_node(ast.GeometryOption("RDB", [name]), i))
        return ast.DRCOp(COUNT, [spec], limits, options, **loc)

    layer = argument(p, _FIELDS, op, "an input layer", layer=True)
    spec = _name(p, _FIELDS, "Expected a via redundancy specification name")
    while (i := _field(p, _FIELDS)) is not None:
        key = p.tokens[i].value
        if key in _PROPERTIES:
            p._field_error(key + " requires QUANTIFY", i)
        p.pos = i + 1
        args = []
        if key == "QUANTIFY":
            while (j := _field(p, _PROPERTIES)) is not None:
                p.pos = j + 1
                args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp(op, [layer, spec], [], options, **loc)


def record(v, n, scope, *, definition=False):
    if definition:
        count = n.variant == "REDUNDANCY COUNT"
        site, name = n, n.name
    else:
        count = n.op == COUNT
        site = n.operands[0 if count else 1]
        name = site.value
        if scope.macro_owner and name.upper() in scope.macro_owner.params:
            return
    _record_spec(v, count, name, None if definition else site, scope)


def record_transition(v, name, site, scope):
    if site is not None and ("$" in name or scope.macro_owner and name.upper() in scope.macro_owner.params):
        return
    _record_spec(v, "transition", name, site, scope)


def _record_spec(v, kind, name, site, scope):
    region = v.symbol_table.guards.resolve(scope.branch_path)
    if region is not None:
        v.via_specs.append(((kind, name.upper()), scope.lexical_owners, scope.macro_owner, region, site))


def finish(v):
    if not v.via_specs:
        return
    specs = defaultdict(list)
    for order, (key, owners, macro, region, site) in enumerate(v.via_specs):
        if site is None:
            specs[key, owners].append((order, macro, region))
    for order, (key, owners, macro, region, site) in enumerate(v.via_specs):
        if site is None:
            continue
        all_defs, prior = set(), set()
        for depth in range(len(owners) + 1):
            for pos, owner, path in specs.get((key, owners[:depth]), ()):
                all_defs.add(path)
                # An enclosing definition can precede macro expansion even if it
                # follows its unexpanded body. Local definitions keep their order.
                if key[0] is not True or pos < order or macro is not None and owner is not macro:
                    prior.add(path)
        level = coverage(prior, region)
        if level == 2:
            continue
        full = coverage(all_defs, region)
        if key[0] == "transition":
            if level:
                v.warning("semantic.transition.conditional_spec","The via specification is not available on every path",site)
            else:
                v.warning("semantic.transition.unknown_spec","No matching DFM SPEC VIA",site)
        elif full == 2 and not level:
            v.error("semantic.via.spec_order", "The count specification must precede this operation", site)
        elif level or full:
            v.warning("semantic.via.conditional_spec", "The required specification is not available on every path", site)
        else:
            v.warning("semantic.via.unknown_spec", "No matching via redundancy specification", site)


def validate(v, n, scope):
    record(v, n, scope)
    seen = set()
    for f in n.modifiers:
        group = "mode" if f.kind in _MODES else f.kind
        if group in seen:
            v.error("semantic.via.option", "Repeated or conflicting via redundancy option", f)
        seen.add(group)
        if f.kind == "QUANTIFY":
            flags = set()
            for child in f.arguments:
                if child.kind in flags:
                    v.error("semantic.via.option", "Repeated QUANTIFY property", child)
                flags.add(child.kind)
    if n.op != COUNT:
        return
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for c in n.constraints:
        x = constant_number(c.value, lookup=lookup)
        if x is not None and (x < 0 or not x.is_integer() or x == 0 and c.op == "<"):
            v.error("semantic.via.count", "Expected a nonnegative integer count; < 0 is not permitted", c.value)
    check_interval(v, n.constraints, "semantic.via.interval", lookup)
