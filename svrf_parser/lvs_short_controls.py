"""Short-path and seed-promotion limits and the high-short cell-list exclusion."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .layout_cell_lists import local_owner, name_value, valid_name
from .measurement_fields import atom_end, head, reject_bracket_field
from .numeric_expression import constant_number, integral_literal
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T

SHORTS = ("LVS", "MAXIMUM", "SHORT", "RESULTS")
SEEDS = ("LVS", "SHOW", "SEED", "PROMOTIONS", "MAXIMUM")
CELLS = ("LVS", "LAYOUT", "DISABLE", "HIGH", "SHORTS", "CELL", "LIST")
HEADS = {SHORTS, SEEDS, CELLS}
_ONCE = {
    SHORTS: "semantic.lvs_short_controls.duplicate_short_results",
    SEEDS: "semantic.lvs_short_controls.duplicate_seed_promotions",
}


def _dangling(p, i):
    return (p.tokens[i].type in {T.IDENT, T.NUMBER}
            and p.tokens[p._compact_field_end(i)-1].raw in {":", "::"})


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if _dangling(p, i):
        return False
    if directive_scalars.boundary(p, i, field=field) or t.raw == "(" and p._segmenter.starts_infix_line(i):
        return True
    op = atom_end(p, i) if t.type in {T.IDENT, T.NUMBER, T.STRING} else None
    return (op is not None and head(p, op, {"SIZE"})
            and head(p, p._next_non_newline_index(op+1), {"BY"}))


def _after_sign(p, i):
    return p._next_non_newline_index(i+1) if p.tokens[i].raw in {"+", "-"} else i


def _bad_field(p, i, message):
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        reject_bracket_field(p, "An LVS short-control field")
    # Skip a qualified field as a unit, even if its tail looks like a command.
    end = _after_sign(p, i)
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end):
        # Do not complete a broken qualifier with the next statement's name.
        end = p._compact_field_end(end) if _dangling(p, end) else atom_end(p, end) or end + 1
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _list_name(p, i):
    t = p.tokens[i]
    if t.type == T.STRING:
        p.pos = i + 1
        return p._finish_node(ast.StringLiteral(t.value), i)
    if t.type not in {T.IDENT, T.NUMBER}:
        _bad_field(p, i, "Expected a layout cell list name")
    # Preserve the literal spelling and span for the shared cell-list lookup.
    end = p._compact_field_end(i)
    if any(t.raw in {"*", "/"} for t in p.tokens[i:end]):
        _bad_field(p, i, "Expected a list name, not a cell pattern")
    p.pos = end
    return p._finish_node(ast.LayerRef("".join(t.raw for t in p.tokens[i:end])), i)


def _limit(p, i, command):
    if command == SHORTS and head(p, i, {"ALL"}):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("ALL", []), i)
    j = _after_sign(p, i)
    if p.tokens[j].type != T.NUMBER or j != i and (_dangling(p, j) or _boundary(p, j, field=True)):
        _bad_field(p, i, "Expected a number or ALL" if command == SHORTS else "Expected a number")
    p.pos = j + 1
    value = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-value if p.tokens[i].raw == "-" else value), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if _dangling(p, i):
        _bad_field(p, i, "Incomplete qualified name in LVS short control")
    if not _boundary(p, i, field=True):
        command = tuple(words)
        args.append(_list_name(p, i) if command == CELLS else _limit(p, i, command))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _bad_field(p, i, "Unexpected extra field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument after " + " ".join(node.keywords), node)
        return
    site = node.arguments[0]
    if tuple(node.keywords) == CELLS:
        name, namespace = name_value(site), local_owner(site, scope)
        if namespace is None and not valid_name(name):
            v.error("semantic.cell_list.list_name", "Invalid layout cell list name", site)
        elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
            v.cell_lists.use(site, name, scope.branch_path, "semantic.cell_list.", namespace=namespace)
    elif isinstance(site, ast.NumberLiteral):
        x = constant_number(site, on_error=v.error, require_finite=True)
        if x is not None and (x <= 0 or not x.is_integer() or not integral_literal(site)):
            v.error("semantic.directive.invalid_value", "Expected a positive integer", site)


def check_once(v, statements):
    seen = {key: set() for key in _ONCE}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        key = tuple(node.keywords)
        if key not in seen:
            continue
        level = coverage(seen[key], region)
        if level:
            report = v.error if level == 2 else v.warning
            report(_ONCE[key], " ".join(key) + " may be specified only once", node)
        seen[key].add(region)
