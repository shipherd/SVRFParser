"""PERC procedure groups and accumulated report options."""

from . import ast
from .exceptions import ParseError
from .layout_input_layers import _postfix, _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding, guarded_fields, intersection
from .rule_groups import closed_string
from .tokens import TokenType as T

GROUP = ("PERC", "GROUP")
REPORT = ("PERC", "REPORT", "OPTION")
HEADS = {GROUP, REPORT}

_RESERVED = {
    "ALL", "PARALLEL", "SELECTTYPE", "INFO", "PATTERN", "UNWAIVABLE",
    "INIT", "REDUCTION", "XFORM", "INJECTION", "SELECT",
}
_FLAGS = {
    "ALL_NET_TYPE", "BX", "MIN_MAX_VOLTAGE_ONLY", "NO_DEVICE_PIN", "NO_NET_TYPE",
    "NO_NET_VOLTAGE", "PREFER_NETS_FILTER", "PRINT_TVF_WARNING", "SHORT_NETS_FILTER",
    "SKIP_PASSED_CELL", "SKIP_RESULT_PROPERTY", "SKIP_WAIVED_RESULT", "TRACK_RESULT_SUBTITLE",
}
_CONFLICTS = {
    "ALL_NET_TYPE": "NO_NET_TYPE", "NO_NET_TYPE": "ALL_NET_TYPE",
    "MIN_MAX_VOLTAGE_ONLY": "NO_NET_VOLTAGE", "NO_NET_VOLTAGE": "MIN_MAX_VOLTAGE_ONLY",
}
_INVALID = "semantic.directive.invalid_value"


def _qualified(p, i):
    return p.tokens[p._next_non_newline_index(i+1)].raw in {":", "::"}


def _boundary(p, i, group=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i)
            or t.type == T.IDENT and not _qualified(p, i) and p._field_starts_statement(i)):
        return True
    if not group:
        return next_field_infix(p, i)
    end = atom_end(p, i)
    if end is None:
        return False
    if t.raw == "(" and head(p, end, p._segmenter.config.infix_words):
        return True
    # A complete prefix operation owns its inputs, not the preceding procedure.
    return _postfix(p, end) or next_field_infix(p, i) and not _prefix_operation(p, end)


def _bad_field(p, i, message, group=False):
    end = i
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end, group):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None and p.tokens[close].line == p.tokens[end].line:
                end = close
        elif group and p.tokens[end].raw == "(":
            stop = atom_end(p, end)
            if stop is not None and p.tokens[stop-1].line == p.tokens[end].line:
                end = stop-1
        elif group and p.tokens[end].type in NAME_PART_TYPES:
            while p.tokens[end+1].raw in {":", "::"} and p.tokens[end+2].type in NAME_PART_TYPES:
                end += 2
        end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _check_group_name(p, i):
    # Check before definition lookahead can join a dangling scope to the next row.
    while True:
        t = p.tokens[i]
        if t.type == T.STRING and not closed_string(t.raw):
            _bad_field(p, i, "Unterminated PERC name", True)
        sep = p._next_non_newline_index(i+1)
        if p.tokens[sep].raw not in {":", "::"}:
            return
        part = p._next_non_newline_index(sep+1)
        split = (part != sep+1 or t.end_offset == p.tokens[sep].offset
                 and p.tokens[sep].end_offset != p.tokens[part].offset)
        if p.tokens[part].type not in NAME_PART_TYPES or split and _boundary(p, part, True):
            _bad_field(p, sep, "Expected a qualified PERC name", True)
        i = part


def _name(p, i, procedure):
    t = p.tokens[i]
    end = atom_end(p, i) if t.type in NAME_PART_TYPES else i + 1
    if end is None:
        _bad_field(p, i, "Expected a qualified PERC name")
    # A dangling separator must not turn the next declaration into a name part.
    if end > i+1 and p.tokens[end-2].type == T.NEWLINE and p._field_starts_statement(end-1):
        sep = end - 2
        while p.tokens[sep].type == T.NEWLINE:
            sep -= 1
        _bad_field(p, sep, "Expected a qualified PERC name")
    # Keep a split wildcard with its procedure for one located diagnostic.
    if procedure and t.type != T.STRING:
        while p.tokens[end].offset == p.tokens[end-1].end_offset and (
                p.tokens[end].raw in {"*", "?"} or p.tokens[end-1].raw.endswith(("*", "?"))
                and p.tokens[end].type in {T.IDENT, T.NUMBER}):
            end += 1
    p.pos = end
    value = name_from_span(p.tokens, i, end, preserve_case=True)
    quoted = any(part.type == T.STRING for part in p.tokens[i:end])
    return p._finish_node(ast.StringLiteral(value) if quoted else ast.TraceName(value), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    report = tuple(words) == REPORT
    args = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if not report and t.type in NAME_PART_TYPES:
            _check_group_name(p, i)
        if _boundary(p, i, not report):
            break
        procedure = not report and bool(args)
        if report and head(p, i, _FLAGS) and not _qualified(p, i):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(t.value, []), i))
        elif ((t.type in NAME_PART_TYPES and not (report and t.type == T.NUMBER))
              or procedure and t.raw in {"*", "?"}):
            args.append(_name(p, i, procedure))
        else:
            _bad_field(p, i, "Unexpected field in " + " ".join(words), not report)
    return ast.Directive(words, args, **p._loc(start))


def _report(v, args, scope):
    local = {}
    for arg in args:
        if not isinstance(arg, ast.GeometryOption) or arg.kind not in _FLAGS:
            v.error(_INVALID, "Unknown PERC report option", arg)
        elif arg.kind in _CONFLICTS and arg.kind not in local:
            if _CONFLICTS[arg.kind] in local:
                v.warning(_INVALID, "Conflicting PERC report options", arg)
            local[arg.kind] = arg

    if not local or scope.lexical_owners:
        return
    region = v.symbol_table.guards.resolve(scope.branch_path)
    if region is None:
        return
    if not hasattr(v, "_perc_options"):
        v._perc_options = {}
    for name, arg in local.items():
        opposite = _CONFLICTS[name]
        previous = v._perc_options.setdefault(name, set())
        # A repeat only introduces a conflict on paths where this flag is new.
        if opposite not in local and coverage_excluding(v._perc_options.get(opposite, ()), previous, region):
            v.warning(_INVALID, "Conflicting PERC report options", arg)
        previous.add(region)


def validate(v, node, scope):
    args = node.arguments
    report = tuple(node.keywords) == REPORT
    if len(args) < (1 if report else 2):
        message = "Expected a PERC report option" if report else "Expected a PERC group name and a procedure"
        v.error("semantic.directive.missing_argument", message, node)
        return
    if report:
        _report(v, args, scope)
        return

    # Macro templates do not declare groups in the enclosing deck.
    if not hasattr(v, "_perc_groups"):
        v._perc_groups = {}
    paths = {} if scope.lexical_owners else v._perc_groups
    path = scope.branch_path

    def seen(role, name):
        return any(v.symbol_table.paths_overlap(prev, path) for prev in paths.get((role, name), ()))

    for i, arg in enumerate(args):
        role = "procedure" if i else "group"
        name = arg.name if isinstance(arg, ast.TraceName) else arg.value
        if not name or i and ("*" in name or "?" in name):
            v.error(_INVALID, "Expected a nonempty literal PERC name", arg)
            continue
        if not i and ascii_name_key(name) in _RESERVED:
            v.error(_INVALID, "Reserved PERC group name", arg)
            continue
        if not i and seen("group", name):
            v.error(_INVALID, "Duplicate PERC group name", arg)
        elif seen("group" if i else "procedure", name):
            v.error(_INVALID, "PERC group and procedure names must differ", arg)
        paths.setdefault((role, name), set()).add(path)


def _check_load(v, load, region, groups):
    selected, explicit = {}, {}
    selectors, typed, info = set(), set(), set()
    patterns = False
    for item, owner in guarded_fields(load.body, v.symbol_table.guards, region):
        if isinstance(item, ast.Directive):
            words = item.keywords
            if words == ["SELECT"]:
                selectors.add(owner)
            elif words == ["PATTERN"]:
                patterns = True  # PATTERN has its own missing-selection diagnostics.
            elif words[:1] == ["SELECTTYPE"]:
                typed.add(owner)
                if words[1:] == ["INFO"]:
                    info.add(owner)
                elif words[1:] != ["UNWAIVABLE"]:
                    v.error(_INVALID, "Expected INFO or UNWAIVABLE", item)
            continue
        if isinstance(item, ast.PercGroup):
            if not item.items:
                v.error("semantic.directive.missing_argument", "Expected a PERC procedure in parentheses", item)
                return
            sites = item.items
        elif isinstance(item, ast.StringLiteral):
            sites = (item,)
        else:
            continue
        for site in sites:
            name = site.value
            if not name:
                v.error(_INVALID, "Expected a nonempty PERC procedure", site)
                return
            # Distinct groups may overlap. Only literal selectors must be
            # unique; INFO membership is checked after expansion.
            names = []
            for declaration, members in groups.get(name, ()):
                active = intersection(owner, declaration)
                if active is not None:
                    names.extend((member, active) for member in members)
            if coverage(typed, owner):
                if selected and coverage(info, owner) == 2:
                    level = min(coverage(selected.get(key, ()), active) for key, active in names or [(name, owner)])
                    if level < 2:
                        (v.warning if level else v.error)(
                            "semantic.perc.unselected_procedure", "INFO requires a selected procedure", site)
                continue
            if coverage(selectors, owner) != 2:
                continue
            previous = explicit.setdefault(name, set())
            if level := coverage(previous, owner):
                (v.error if level == 2 else v.warning)(
                    "semantic.perc.duplicate_selection", "Procedure already selected in this PERC LOAD", site)
            previous.add(owner)
            selected.setdefault(name, set()).add(owner)
            for key, active in names:
                selected.setdefault(key, set()).add(active)
    if not patterns and not selected:
        v.error("semantic.directive.missing_argument", "Expected SELECT and a PERC procedure", load)


def finish(v, statements):
    groups, loads = {}, []
    for node, region, _ in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.PercLoad):
            loads.append((node, region))
        elif isinstance(node, ast.Directive) and tuple(node.keywords) == GROUP and len(node.arguments) >= 2:
            name, *members = (a.name if isinstance(a, ast.TraceName) else a.value for a in node.arguments)
            groups.setdefault(name, []).append((region, members))
    for load, region in loads:
        _check_load(v, load, region, groups)
