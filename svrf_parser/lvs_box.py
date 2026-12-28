"""LVS box cell lists, pin swaps and explicit hierarchy correspondences."""

from . import ast, lvs_devices, lvs_spice_cells
from .exceptions import ParseError
from .layout_extents import original_layer_list
from .measurement_fields import atom_end, head, next_field_infix, no_extra_field
from .name_syntax import NAME_PART_TYPES, ascii_name_key, matches_name
from .preprocessor_guards import (
    compatible, configuration_rows, coverage, coverage_excluding, guaranteed, intersection, split_query,
)
from .rule_groups import closed_string
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

BOX = ("LVS", "BOX")
HCELL = ("HCELL",)
PEEK = (*BOX, "PEEK", "LAYER")
HEADS = {BOX, HCELL, PEEK}
_OPTIONS = {"BLACK", "LAYOUT", "ONLY", "TRANSFORM", "SOURCE"}


def _fail(p, message, i):
    if p._field_definition(i) or p._field_starts_statement(i) or next_field_infix(p, i):
        t = p.tokens[i]
        raise ParseError(message, t.line, t.col, t, recovery_end=i, recovery_limit=i)
    p._field_error(message, i)


def _key(p, i):
    if not head(p, i, _OPTIONS) or lvs_spice_cells._qualified(p, i):
        return None
    word = p.tokens[i].value
    return lvs_spice_cells._side(p, i) if word in {"LAYOUT", "SOURCE"} else word


def _operation(p, i):
    # A complete prefix operation takes no input from the preceding list.
    op = atom_end(p, i)
    if op is None:
        return False
    if lvs_spice_cells._postfix(p, op, can_be_name=p.tokens[i].type in {T.STRING, T.IDENT}):
        return True
    if p.tokens[i].raw == "(":
        if not lvs_spice_cells._boundary(p, i):
            return False
    elif not next_field_infix(p, i):
        return False
    return not lvs_spice_cells._prefix_operation(p, op)


def _check_name(p, i):
    # Check before definition lookahead can join a trailing separator to the next row.
    if p.tokens[i].type not in {T.IDENT, T.STRING}:
        return
    end = lvs_spice_cells._name_end(p, i, guard=True)
    if p.tokens[end].raw in {":", "::"}:
        lvs_spice_cells._error(p, end, "Incomplete qualified name in LVS BOX")
    for j in range(i, end):
        t = p.tokens[j]
        if t.type == T.IDENT and "?" in t.raw:
            lvs_spice_cells._error(p, j, "Quote wildcard names in LVS BOX")
        if t.type == T.STRING and not t.value:
            lvs_spice_cells._error(p, j, "Expected a nonempty name in LVS BOX")
        if t.type == T.STRING and not closed_string(t.raw):
            lvs_spice_cells._error(p, j, "Unterminated name in LVS BOX")


def _peek_stop(p, i):
    _check_name(p, i)
    return _operation(p, i)


def _option(p, args, first, second=None):
    start = p._next_non_newline_index()
    if _key(p, start) != first:
        return False
    p.pos = start + 1
    if second:
        i = p._next_non_newline_index()
        if _key(p, i) == second:
            p.pos = i + 1
            first += " " + second
        elif first == "TRANSFORM":
            lvs_spice_cells._error(p, i, "Expected SOURCE after TRANSFORM")
    args.append(lvs_devices._option(p, start, first))
    return True


def _swaps(p, start):
    p.pos = start + 1
    pins = []
    closed = atom_end(p, start) is not None
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.raw == ")":
            p.pos = i + 1
            if len(pins) < 2:
                lvs_spice_cells._error(p, i, "Expected at least two pins in an LVS BOX swap list")
            return p._finish_node(ast.PercGroup(pins), start)
        _check_name(p, i)
        if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
                or (not closed or i != p.pos) and not lvs_spice_cells._qualified(p, i) and p._field_starts_statement(i)
                and p.tokens[p._next_non_newline_index(i+1)].raw != ")"):
            lvs_spice_cells._error(p, i, "Expected an LVS BOX pin or ')'")
        if pins and p.tokens[p.pos-1].end_offset == t.offset:
            lvs_spice_cells._error(p, i, "Expected a separator between LVS BOX pins")
        pins.append(lvs_spice_cells._name(p, i))


def _name(p, label, reserved=(), *, required=True):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if reserved:
        _check_name(p, i)
    # A required inline name may be a keyword alias or a bare operation name.
    literal = (required and i == p.pos and t.type == T.IDENT and
               (t.raw.upper() != t.value or p.tokens[i+1].type in {T.NEWLINE, T.EOF}))
    if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
            or not literal and (_operation(p, i) if reserved else next_field_infix(p, i))
            or t.type == T.IDENT and not lvs_spice_cells._qualified(p, i)
            and (t.value in reserved or not literal and p._field_starts_statement(i))):
        if not required:
            return None
        if reserved:
            lvs_spice_cells._error(p, i, "Expected " + label)
        _fail(p, "Expected " + label, i)
    return lvs_spice_cells._name(p, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    if tuple(words) == PEEK:
        args = original_layer_list(p, (), _peek_stop)
        i = p._next_non_newline_index()
        _check_name(p, i)
        if not args:
            lvs_spice_cells._error(p, i, "LVS BOX PEEK LAYER requires a layer")
    elif tuple(words) == HCELL:
        args.append(_name(p, "an HCELL layout name"))
        args.append(_name(p, "an HCELL source name"))
    else:
        _option(p, args, "BLACK")
        layout = _option(p, args, "LAYOUT", "ONLY")
        source = _option(p, args, "TRANSFORM", "SOURCE") or _option(p, args, "SOURCE")
        cell = _name(p, "an LVS BOX cell", _OPTIONS)
        while cell is not None:
            args.append(cell)
            while p.tokens[i := p._next_non_newline_index()].raw == "(":
                if _operation(p, i):
                    break
                args.append(_swaps(p, i))
            cell = _name(p, "an LVS BOX cell", _OPTIONS, required=False)
        # The final worked example also uses postfix LAYOUT and SOURCE TRANSFORM.
        if not layout and not source:
            if not _option(p, args, "LAYOUT"):
                _option(p, args, "SOURCE", "TRANSFORM")
            i = p._next_non_newline_index()
        if _key(p, i):
            lvs_spice_cells._error(p, i, "Unexpected qualifier after an LVS BOX cell")
    i = p._next_non_newline_index()
    t = p.tokens[i]
    pair = tuple(words) == HCELL
    following = (next_field_infix(p, i) or t.raw == "(" and p._segmenter.starts_infix_line(i)
                 if pair else _operation(p, i))
    if following:
        return ast.Directive(words, args, **p._loc(start))
    if (t.raw in {"(", ")", "[", "]", ",", "*", ":", "::"}
            or t.type in NAME_PART_TYPES and not p._field_definition(i)
            and not (t.type == T.IDENT and not lvs_spice_cells._qualified(p, i) and p._field_starts_statement(i))):
        message = "Unexpected field in " + " ".join(words)
        if pair:
            _fail(p, message, i)
        lvs_spice_cells._error(p, i, message)
    no_extra_field(p, " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _text(name):
    return lvs_spice_cells._property_name(name)


def _options(node):
    return {a.kind for a in node.arguments if isinstance(a, ast.GeometryOption)}


_TRANSFORM = {"TRANSFORM SOURCE", "SOURCE TRANSFORM"}
_LAYOUT = {"LAYOUT", "LAYOUT ONLY"}
_SOURCE = _TRANSFORM | {"SOURCE"}


def validate(v, node, scope):
    if tuple(node.keywords) == PEEK:
        for layer in node.arguments:
            validate_original_operand(v, layer, scope, "LVS BOX PEEK LAYER", "semantic.lvs_box.")
            v._validate_value(layer, scope, context="layer")
        return
    # Generic directive trees may retain the longer head as positional fields.
    if tuple(node.keywords) == BOX and node.arguments == ["PEEK", "LAYER"]:
        v.error("semantic.directive.missing_argument", "LVS BOX PEEK LAYER requires at least 1 argument(s)", node)
        return
    if tuple(node.keywords) == HCELL:
        left, right = (_text(a).count("*") for a in node.arguments)
        if left and right and left != right:
            v.error("semantic.hcell.wildcard_count", "HCELL patterns need equal wildcard counts", node.arguments[1])
        return
    options = _options(node)
    if options & _TRANSFORM and options & _LAYOUT:
        v.error("semantic.lvs_box.transform_layout", "TRANSFORM SOURCE requires a separate LVS BOX LAYOUT", node)
    _check_pins(node, v.error)


def _check_pins(node, report, *, case_only=False):
    seen, spellings = set(), set()
    for arg in node.arguments:
        if isinstance(arg, ast.PercGroup):
            for pin in arg.items:
                name = _text(pin)
                if case_only:
                    # Exact repeats were already diagnosed during local validation.
                    if name in spellings:
                        continue
                    spellings.add(name)
                    name = ascii_name_key(name)
                if name in seen:
                    report("semantic.lvs_box.duplicate_pin", "Pin occurs twice in this cell's swap lists", pin)
                seen.add(name)
        else:
            seen.clear()
            spellings.clear()


def _pin_case(options, region, layout_cases, source_cases):
    layout, source = bool(options & _LAYOUT), bool(options & _SOURCE)
    if layout != source:
        return coverage(layout_cases if layout else source_cases, region)
    # Both sides (also the default) must be sensitive in the same configuration.
    level = min(coverage(layout_cases, region), coverage(source_cases, region))
    if level == 1 and not any(compatible(r, region) and coverage(source_cases, region, within=r)
                              for r in layout_cases):
        return 0
    return level


def _remaining(region, blocked):
    # Split only branches where an exclusion can remove a member of the triple.
    pending = [region]
    # Bound independent nested exclusions; only report proven survivors.
    budget = 256
    while pending and budget:
        budget -= 1
        r = pending.pop()
        owner = next((b for b in blocked if compatible(b, r)), None)
        if owner is None:
            yield r
        elif not guaranteed(owner, r):
            for arm in split_query(r, owner):
                pending.append(r.arm(arm.test, arm.side))


def _conflicts(rows, sensitive, exclusions):
    # A forbidden component has a central pair with a different neighbour
    # at each end. Two distinct neighbours per branch suffice to find one.
    names, removed = [], []
    index = ({}, {})
    for i, (_, region, pair) in enumerate(rows):
        key = pair if sensitive else tuple(map(ascii_name_key, pair))
        blocked = [r for pattern, r in exclusions
                   if any(matches_name(pattern if sensitive else ascii_name_key(pattern), name) for name in key)]
        removed.append(blocked)
        if blocked and coverage(blocked, region) == 2:
            names.append(None)
            continue
        names.append(key)
        for side in (0, 1):
            choices = index[side].setdefault(key[side], {}).setdefault(region, [])
            if not choices or len(choices) == 1 and names[choices[0]][1-side] != key[1-side]:
                choices.append(i)

    def alternatives(side, key):
        for region, choices in index[side][key[side]].items():
            for j in choices:
                if names[j][1-side] != key[1-side]:
                    yield j, region
                    break

    conflicts = {}
    for i, key in enumerate(names):
        if key is None:
            continue
        for j, left in alternatives(0, key):
            both = intersection(rows[i][1], left)
            if both is not None:
                for k, right in alternatives(1, key):
                    if (common := intersection(both, right)) is not None:
                        blocked = removed[i] + removed[j] + removed[k]
                        for active in _remaining(common, blocked) if blocked else (common,):
                            conflicts.setdefault(max(i, j, k), set()).add(active)
    return conflicts


def check_hcells(v, statements):
    rows, cases, exclusions = [], set(), []
    layouts, transforms = [], []
    swaps, layout_cases, source_cases = [], set(), set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, (ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript)):
            layouts.append(("*", region))
        if not isinstance(node, ast.Directive):
            continue
        if tuple(node.keywords) == BOX:
            options = _options(node)
            if certain and any(isinstance(a, ast.PercGroup) for a in node.arguments):
                swaps.append((node, options, region))
            for cell in node.arguments:
                if not isinstance(cell, (ast.TraceName, ast.StringLiteral)):
                    continue
                name = ascii_name_key(_text(cell))
                if options & _LAYOUT or not options & _SOURCE:
                    layouts.append((name, region))
                elif certain and options & _TRANSFORM and not any(c in name for c in "*$"):
                    transforms.append((name, region, cell))
            continue
        if not certain:
            continue
        if tuple(node.keywords) == HCELL:
            pair = tuple(map(_text, node.arguments))
            # Expanding a wildcard requires the external hierarchy.
            if all("*" not in name for name in pair):
                rows.append((node, region, pair))
        elif node.keywords == ["LAYOUT", "CASE", "YES"]:
            layout_cases.add(region)
        elif node.keywords == ["SOURCE", "CASE", "YES"]:
            source_cases.add(region)
        elif node.keywords[:3] == ["LVS", "COMPARE", "CASE"] and "STRICT" not in node.keywords:
            if any(a in ("YES", "TYPES") for a in node.keywords[3:] + node.arguments):
                cases.add(region)
        elif node.keywords == ["LVS", "EXCLUDE", "HCELL"]:
            exclusions.extend((_text(cell), region) for cell in node.arguments)
    for node, options, region in swaps:
        sensitive = _pin_case(options, region, layout_cases, source_cases)
        if sensitive != 2:
            _check_pins(node, v.warning if sensitive else v.error, case_only=True)
    for name, region, cell in transforms:
        owners = {r for pattern, r in layouts if "$" in pattern or matches_name(pattern, name)}
        if not coverage(owners, region):
            v.error("semantic.lvs_box.transform_layout", "TRANSFORM SOURCE requires a separate LVS BOX LAYOUT", cell)
    if len(rows) < 3:
        return
    folded = _conflicts(rows, False, exclusions)
    exact = _conflicts(rows, True, exclusions) if cases else {}
    for i in sorted(folded.keys() | exact.keys()):
        node, region, _ = rows[i]
        level = coverage_excluding(folded.get(i, ()), cases, region)
        if i in exact:
            # A conditional CASE setting cannot downgrade a conflict in both modes.
            if coverage(exact[i], region) == 2 and coverage(folded.get(i, ()), region) == 2:
                level = 2
            else:
                active = {r for owner in exact[i] for case in cases if (r := intersection(owner, case)) is not None}
                level = max(level, coverage(active, region))
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.hcell.many_to_many", "HCELL mappings cannot be many-to-many", node)
