"""Explicit LVS net correspondences and initial correspondence relaxation."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .preprocessor_guards import compatible, configuration_rows, coverage
from .tokens import TokenType as T


CPOINT = ("LVS", "CPOINT")
RELAX = ("LVS", "RELAX", "INITIAL", "CPOINTS")
HEADS = {CPOINT, RELAX}
_MODES = {"NONE", "SELECT"}


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw in {"/", ":", "::"}:
            # A keyword inside an unquoted path is not a new statement.
            end = p._compact_field_end(end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _net(p, side):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES and p.tokens[i+1].raw in {":", "::"} and p.tokens[i+2].type == T.NEWLINE:
        _issue(p, i + 1, "Quote net names containing special characters")
    if t.type not in NAME_PART_TYPES or _boundary(p, i):
        _issue(p, i, "Expected an LVS CPOINT " + side + " net name")
    p.pos = i + 1
    # Even a numeric SPICE node is a literal name, not a scalar.
    field = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
    return p._finish_node(field, i)


def _key(p, i, choices):
    return head(p, i, choices) and not next_field_infix(p, i)


def _relax(p):
    i = p._next_non_newline_index()
    if not _key(p, i, _MODES):
        _issue(p, i, "Expected NONE or SELECT in LVS RELAX INITIAL CPOINTS")
    mode = p.tokens[i].value
    p.pos = i + 1
    args = [p._finish_node(ast.GeometryOption(mode, []), i)]
    i = p._next_non_newline_index()
    if mode == "SELECT" and _key(p, i, {"SOFT"}):
        j = p._next_non_newline_index(i + 1)
        if not _key(p, j, {"ONLY"}):
            _issue(p, j, "Expected ONLY after SOFT")
        p.pos = j + 1
        args.append(p._finish_node(ast.GeometryOption("SOFT ONLY", []), i))
        i = p._next_non_newline_index()
    if _key(p, i, {"STRICT"}):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("STRICT", []), i))
    return args


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = [_net(p, "layout"), _net(p, "source")] if tuple(words) == CPOINT else _relax(p)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _name(field):
    return field.value if isinstance(field, ast.StringLiteral) else field.name


def validate(v, node, scope):
    if tuple(node.keywords) == CPOINT:
        for field in node.arguments:
            if not _name(field):
                v.error("semantic.directive.invalid_value", "Expected a nonempty net name", field)


def _record(index, name, mate, region, cases, sensitive):
    # Per branch, two different mates suffice to conflict with any later pair.
    owners = index.setdefault(name, {})
    conflict = False
    for owner, previous in owners.items():
        if previous != mate and compatible(owner, region):
            level = coverage(cases, region, within=owner)
            if (sensitive and level) or (not sensitive and level < 2):
                conflict = True
                break
    if owners.setdefault(region, mate) != mate:
        owners[region] = None
    return conflict


def finish(v, statements):
    rows, cases = [], set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        if tuple(node.keywords) == CPOINT:
            rows.append((node, region))
        elif node.keywords[:3] == ["LVS", "COMPARE", "CASE"]:
            options = node.keywords[3:] or node.arguments
            if "STRICT" not in options and ("YES" in options or "NAMES" in options):
                cases.add(region)
    if len(rows) < 2:
        return
    folded, exact = ({}, {}), ({}, {})
    for node, region in rows:
        names = tuple(map(_name, node.arguments))
        if not all(names):
            continue
        keys = tuple(map(ascii_name_key, names))
        for side, field in enumerate(node.arguments):
            conflict = _record(folded[side], keys[side], keys[1-side], region, cases, False)
            if cases:
                conflict |= _record(exact[side], names[side], names[1-side], region, cases, True)
            if conflict:
                v.warning("semantic.lvs_cpoint.conflict", "Net has conflicting LVS CPOINT mappings", field)
