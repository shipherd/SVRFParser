"""Via redundancy selections, count intervals and named specification references."""

from collections import defaultdict

from . import ast, directive_scalars
from .measurement_fields import argument, atom_end, bound, check_count_interval, head
from .numeric_expression import integral_operand
from .preprocessor_guards import coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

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


def _next_directive(p, i):
    # A keyword on its own can still name a variable or a report.
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].type in {T.IDENT, T.STRING, T.NUMBER}
            and not head(p, i+1, _REPORT) and p._field_starts_statement(i))


def _name(p, choices, label, *, path=False):
    i = p._next_non_newline_index()
    if path and _next_directive(p, i):
        directive_scalars.issue(p, i, label)
    value = None if head(p, i, choices) else p._literal_field(path=path)
    if not value:
        p._field_error(label, i)
    return p._finish_node(ast.StringLiteral(str(value)), i)


def _counts(p):
    limits = []
    while True:
        i = p._next_non_newline_index()
        if p.tokens[i].raw not in p._segmenter.config.comparison_symbols:
            return limits
        # A dangling sign or open group must not absorb the next directive.
        j = p._next_non_newline_index(i + 1)
        while p.tokens[j].raw in {"+", "-", "!", "~"}:
            j = p._next_non_newline_index(j + 1)
        if _next_directive(p, j) or p.tokens[j].raw == "(" and atom_end(p, j) is None:
            directive_scalars.issue(p, j, COUNT + " requires a constraint value")
        limits.append(bound(p, i, _REPORT, COUNT, keep_next=True))


def parse(p, op, loc):
    i = p._next_non_newline_index()
    options = []
    if op == BASE and head(p, i, {"COUNT"}):
        p.pos = i + 1
        spec = _name(p, _REPORT, "Expected a via count specification name")
        limits = _counts(p)
        if not limits:
            p._field_error("DFM REDUNDANT VIAS COUNT requires a count constraint")
        while (i := _field(p, _REPORT)) is not None:
            p.pos = i + 1
            name = _name(p, _REPORT, "RDB requires a filename", path=True)
            options.append(p._finish_node(ast.GeometryOption("RDB", [name]), i))
        if (p.tokens[p.pos].type == T.NUMBER and not head(p, p.pos+1, {"COPY"})
                and not directive_scalars.boundary(p, p.pos)):
            directive_scalars.issue(p, p.pos, "Unexpected extra value after " + COUNT)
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
    _record_spec(v, "transition", name, site, scope)


def record_extend(v, node, scope):
    if isinstance(node, ast.Directive):
        args = node.arguments
        if not args:
            return
        name = args[0].value if isinstance(args[0], ast.StringLiteral) else args[0].name
        site = None
    else:
        site = node.operands[0]
        name = site.value if isinstance(site, ast.StringLiteral) else site.name
    _record_spec(v, "extend", name, site, scope)


def record_contour(v, node, scope):
    if isinstance(node, ast.Directive):
        name = node.arguments[0].value
        _record_spec(v, "contour", name, None, scope)
        for arg in node.arguments[1:]:
            if isinstance(arg, ast.GeometryOption) and arg.kind == "OUTPUT":
                _record_spec(v, ("output", name.upper()), arg.arguments[0].value, None, scope)
    else:
        _record_spec(v, "contour", node.operands[0].value, node, scope)


def _record_spec(v, kind, name, site, scope):
    if kind in ("transition", "extend", "contour") and site is not None:
        if "$" in name or scope.macro_owner and name.upper() in scope.macro_owner.params:
            return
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
        if key[0] == "contour":
            spec, output = site.operands
            if level != 2:
                v.warning("semantic.dfm_contour.conditional_spec" if level else "semantic.dfm_contour.unknown_spec",
                          "The contour specification is not available on every path" if level
                          else "No matching DFM SPEC CONTOUR", spec)
                continue
            name = output.value if isinstance(output, ast.StringLiteral) else output.name
            if "$" in name or macro and name.upper() in macro.params:
                continue
            output_key = ("output", key[1]), name.upper()
            paths = {path for depth in range(len(owners) + 1)
                     for _, _, path in specs.get((output_key, owners[:depth]), ())}
            level = coverage(paths, region)
            if level != 2:
                v.warning("semantic.dfm_contour.conditional_output" if level else "semantic.dfm_contour.unknown_output",
                          "The contour output is not available on every path" if level
                          else "No matching OUTPUT in DFM SPEC CONTOUR", output)
            continue
        if level == 2:
            continue
        full = coverage(all_defs, region)
        if key[0] == "extend":
            if level:
                v.warning("semantic.dfm_extend.conditional_spec", "The extension specification is not available on every path", site)
            else:
                v.warning("semantic.dfm_extend.unknown_spec", "No matching DFM SPEC EXTEND", site)
        elif key[0] == "transition":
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


def _count_value(v, c, lookup):
    if integral_operand(c.value, lookup, quoted_refs=True):
        x = constant_number(c.value, lookup=lookup, on_error=v.error, quoted_refs=True, require_finite=True)
        if x is None:
            return None
        if x >= 0 and x.is_integer() and not (x == 0 and c.op == "<"):
            return x
    v.error("semantic.via.count", "Expected a nonnegative integer count; < 0 is not permitted", c.value)
    return None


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
    values = [_count_value(v, c, lookup) for c in n.constraints]
    check_count_interval(v, n.constraints, "semantic.via.interval", values[:2])
