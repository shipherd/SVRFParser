"""Shorting modes, optional tolerances and LVS cell-list scopes."""

from . import ast, virtual_connect
from .exceptions import ParseError
from .lvs_matrix import matrix_severity
from .lvs_short_controls import _boundary as _short_boundary, _dangling
from .measurement_fields import head
from .name_syntax import ascii_name_key
from .preprocessor_guards import configuration_rows, coverage
from .semantic_device_types import _component
from .tokens import TokenType as T

HEADS = {("LVS", "SHORT", "EQUIVALENT", "NODES")}
_MODES = {"NO", "MATRIX", "PARALLEL", "SPLIT"}
_PREFIX = "semantic.lvs_short_equivalent."


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if (t.type == T.IDENT and p._compact_field_end(i) != i+1
            and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return False
    return t.raw == "{" or _short_boundary(p, i, field=field)


def _bad_field(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        end = p._next_non_newline_index(p._compact_field_end(end))
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i, choices):
    return head(p, i, choices) and p._compact_field_end(i) == i+1 and not _boundary(p, i, field=True)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if not _key(p, i, _MODES):
        _bad_field(p, i, "Expected NO, MATRIX, PARALLEL or SPLIT after LVS SHORT EQUIVALENT NODES")
    mode = p.tokens[i].value
    p.pos = i + 1
    args = [p._finish_node(ast.GeometryOption(mode, []), i)]
    for first, last in (("BY", "SUBTYPE"), ("WITHIN", "TOLERANCE"), ("CELL", "LIST")):
        i = p._next_non_newline_index()
        if not _key(p, i, {first}):
            continue
        if first == "BY" and mode != "SPLIT":
            _bad_field(p, i, "BY SUBTYPE requires SPLIT")
        if first == "CELL" and mode == "MATRIX":
            _bad_field(p, i, "CELL LIST is not allowed with MATRIX")
        j = p._next_non_newline_index(i+1)
        if not _key(p, j, {last}):
            _bad_field(p, j, "Expected " + last + " after " + first)
        p.pos = j + 1
        fields = []
        if first == "CELL":
            j = p._next_non_newline_index()
            if _dangling(p, j) or _boundary(p, j, field=True):
                _bad_field(p, j, "Expected an LVS cell list name")
            # The field-aware check already distinguished a wrapped name from an infix input.
            p.pos = j
            name = virtual_connect._name(p, j)
            if name is None:
                _bad_field(p, j, "Expected an LVS cell list name")
            fields.append(name)
        args.append(p._finish_node(ast.GeometryOption(first + " " + last, fields), i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field after LVS SHORT EQUIVALENT NODES")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    last = node.arguments[-1]
    if last.kind == "CELL LIST" and not virtual_connect.name(last.arguments[0]):
        v.error("semantic.directive.invalid_value", "Expected a nonempty LVS cell list name", last.arguments[0])


# MATRIX needs explicit overrides of four defaults. Other enabled MOS
# reductions also conflict, including component-specific reduction programs.
_PARALLEL = ("LVS", "REDUCE", "PARALLEL", "MOS")
_SPLIT = ("LVS", "REDUCE", "SPLIT", "GATES")
_INJECT = ("LVS", "INJECT", "LOGIC")
_RECOGNIZE = ("LVS", "RECOGNIZE", "GATES")
_REQUIRED = (_PARALLEL, _SPLIT, _INJECT, _RECOGNIZE)
_CONFLICT = "conflict"


def _matrix_setting(words, args):
    if words in {_PARALLEL, _SPLIT}:
        return words if args[0].kind == "NO" else _CONFLICT
    if words == _INJECT:
        return words if args == ["NO"] else _CONFLICT
    if words == _RECOGNIZE and args and isinstance(args[0], ast.GeometryOption):
        if args[0].kind != "NONE":
            return _CONFLICT
        if not any(isinstance(a, ast.GeometryOption) and a.kind == "CELL LIST" for a in args):
            return _RECOGNIZE
    if words == ("LVS", "REDUCE", "SERIES", "MOS") and args[0].kind == "YES":
        return _CONFLICT
    if words == ("LVS", "REDUCE", "SEMI", "SERIES", "MOS") and args == ["YES"]:
        return _CONFLICT
    if words == ("LVS", "REDUCE") and _component(args[0].component_type, types=False)[0] == "M":
        if not any(isinstance(a, ast.GeometryOption) and a.kind == "NO" for a in args[2:]):
            return _CONFLICT
    return None


def finish(v, statements):
    lists = virtual_connect.Configuration()
    controls = {key: set() for key in (*_REQUIRED, _CONFLICT)}
    uses = []
    split_enabled = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.keywords or node.keywords[0] != "LVS":
            continue
        words = tuple(node.keywords)
        if words == virtual_connect.LIST:
            lists.collect(node, words, region, certain)
        elif words in HEADS:
            uses.append((node, region, certain))
        elif certain and (key := _matrix_setting(words, node.arguments)) is not None:
            controls[key].add(region)
            if words == _SPLIT and node.arguments[0].kind == "YES":
                split_enabled.add(region)

    defaults, scoped = set(), {}
    for node, region, certain in uses:
        args = node.arguments
        site = node
        if args[-1].kind == "CELL LIST":
            site = args[-1].arguments[0]
            key = ascii_name_key(virtual_connect.name(site))
            if not key:
                continue
            known, possible = lists.lists.get(key, ((), ()))
            if coverage(known, region) != 2:
                report = v.error if certain and not coverage(possible, region) else v.warning
                report(_PREFIX + "cell_list", "No matching LVS CELL LIST", site)
            if not certain:
                continue
            settings = scoped.setdefault(key, {})
            option = tuple(a.kind for a in args[:-1])
            level = coverage((r for k, paths in settings.items() if k != option for r in paths), region)
            settings.setdefault(option, set()).add(region)
        else:
            if not certain:
                continue
            level = coverage(defaults, region)
            defaults.add(region)
        if level:
            (v.error if level == 2 else v.warning)(
                _PREFIX + "duplicate", "Conflicting LVS SHORT EQUIVALENT NODES settings", site)
        if args[0].kind == "PARALLEL" and (conflict := coverage(split_enabled, region)):
            (v.error if conflict == 2 else v.warning)(
                _PREFIX + "parallel", "PARALLEL conflicts with LVS REDUCE SPLIT GATES YES", args[0])
        if args[0].kind == "MATRIX":
            conflict = matrix_severity(controls, _REQUIRED, _CONFLICT, region)
            if conflict:
                (v.error if conflict == 2 else v.warning)(
                    _PREFIX + "matrix", "MATRIX requires disabled MOS reduction, split gates, gate recognition and logic injection",
                    args[0])
