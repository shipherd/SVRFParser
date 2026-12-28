"""Named, cell-specific unused-device filters for LVS comparison."""

from . import ast, lvs_devices, lvs_select_devices, virtual_connect
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .lvs_netlist_property import _name as _device_name, _name_end, _postfix_measure
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


CONFIGURE = ("LVS", "CONFIGURE", "UNUSED", "FILTER")
APPLY = ("LVS", "APPLY", "UNUSED", "FILTER")
HEADS = {CONFIGURE, APPLY}
_PREFIX = "semantic.lvs_unused_filters."
_SIDES = ("LAYOUT", "SOURCE")
_KEYS = {*_SIDES, "DEVICES", "PROPERTY"}


def _end(p, i):
    end = _name_end(p, i)
    # A dangling qualifier cannot claim a following statement on the same line.
    for j in range(i + 1, end):
        if p.tokens[j].raw in {":", "::"} and p.tokens[j].end_offset != p.tokens[j+1].offset:
            k = p._next_non_newline_index(j+1)
            if p._field_definition(k) or p._field_starts_statement(k) or next_field_infix(p, k):
                return j
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and (_postfix_measure(p, end) or
                                    head(p, end, p._segmenter.config.infix_words) and not _prefix_operation(p, end))
    if t.type not in NAME_PART_TYPES:
        return False
    end = _end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        return False
    if p._field_definition(i) or _postfix_measure(p, end):
        return True
    if next_field_infix(p, i) and not _prefix_operation(p, end):
        return True
    if t.type != T.IDENT or end != i + 1 or p._compact_field_end(i) != end:
        return False
    if t.value in _SIDES:
        return match_tokens(p.tokens, i) is not None
    return p._field_starts_statement(i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(_end(p, end) if p.tokens[end].type in NAME_PART_TYPES else end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i, keys):
    return head(p, i, keys) and atom_end(p, i) == i+1 and p._compact_field_end(i) == i+1 and not _boundary(p, i)


def _name(p, label, *, model=False, device=False, cells=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES:
        _issue(p, i, "Expected " + label)
    # A closing parenthesis disambiguates a wrapped keyword-shaped subtype.
    tail = atom_end(p, i) if model else None
    enclosed = tail is not None and p.tokens[p._next_non_newline_index(tail)].raw == ")"
    end = tail if enclosed else _end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Expected a qualified name")
    if (not enclosed and _boundary(p, i) or not cells and t.type == T.NUMBER and end == i+1
            or device and _key(p, i, _KEYS)):
        _issue(p, i, "Expected " + label)
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    if not (device or model) and t.type != T.STRING:
        compact = p._compact_field_end(i)
        if compact > end:
            if p.tokens[compact-1].raw in {":", "::"}:
                _issue(p, compact-1, "Expected a qualified name")
            p.pos = compact
            return p._finish_node(ast.TraceName("".join(x.raw for x in p.tokens[i:compact])), i)
    if cells and t.type == T.NUMBER and end == i+1:
        return virtual_connect._name(p, i)
    if enclosed:
        return lvs_select_devices.selector_name(p, model=True)
    return _device_name(p, i, label)


def _devices(p, start):
    p.pos = start + 1
    i = p._next_non_newline_index()
    component = _name(p, "a device component type", device=True)
    model = None
    j = p._next_non_newline_index()
    if p.tokens[j].raw == "(" and not _boundary(p, j):
        p.pos = j + 1
        model = _name(p, "a component subtype", model=True)
        if not p._take_field_token(T.SYMBOL, ")"):
            _issue(p, p._next_non_newline_index(), "Expected ')' after a component subtype")
    selector = p._finish_node(ast.DeviceSelector(component, model), i)
    return lvs_devices._option(p, start, "DEVICES", [selector])


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    apply = tuple(words) == APPLY
    i = p._next_non_newline_index()
    if _key(p, i, {"CELL"} if apply else _KEYS):
        _issue(p, i, "Expected an unused filter name")
    args = [_name(p, "an unused filter name")]
    i = p._next_non_newline_index()
    if apply:
        if not _key(p, i, {"CELL"}):
            _issue(p, i, "Expected CELL LIST after the filter name")
        j = p._next_non_newline_index(i + 1)
        if not _key(p, j, {"LIST"}):
            _issue(p, j, "Expected LIST after CELL")
        p.pos = j + 1
        name = _name(p, "an LVS cell list name", cells=True)
        args.append(lvs_devices._option(p, i, "CELL LIST", [name]))
    else:
        for choices in (lvs_devices._FLAGS, {"LAYOUT"}, {"SOURCE"}):
            if _key(p, i, choices):
                p.pos = i + 1
                args.append(lvs_devices._option(p, i, p.tokens[i].value))
                i = p._next_non_newline_index()
        while _key(p, i, {"DEVICES"}):
            args.append(_devices(p, i))
            i = p._next_non_newline_index()
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    name, *options = node.arguments
    if not virtual_connect.name(name):
        v.error("semantic.directive.invalid_value", "Expected a nonempty unused filter name", name)
    for option in options:
        if option.kind == "DEVICES":
            lvs_select_devices.validate(v, option, scope)
        elif option.kind == "CELL LIST" and not virtual_connect.name(option.arguments[0]):
            v.error("semantic.directive.invalid_value", "Expected a nonempty LVS cell list name", option.arguments[0])


def _key_of(site):
    return ascii_name_key(virtual_connect.name(site))


def finish(v, statements):
    # Both namespaces allow forward references. Configurations accumulate;
    # only applications are exclusive, and their key is the list, not the filter.
    lists = virtual_connect.Configuration()
    filters, applied, uses = {}, {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == virtual_connect.LIST:
            lists.collect(node, words, region, certain)
        elif words == CONFIGURE:
            key = _key_of(node.arguments[0])
            if key:
                virtual_connect._remember(filters.setdefault(key, (set(), set())), region, certain)
        elif words == APPLY:
            uses.append((node, region, certain))

    for node, region, certain in uses:
        name, cells = node.arguments
        target, = cells.arguments
        for site, providers, code, message in (
                (name, filters, "filter", "No matching LVS CONFIGURE UNUSED FILTER"),
                (target, lists.lists, "cell_list", "No matching LVS CELL LIST")):
            key = _key_of(site)
            known, possible = providers.get(key, ((), ()))
            if key and coverage(known, region) != 2:
                report = v.error if certain and not coverage(possible, region) else v.warning
                report(_PREFIX + code, message, site)
        if key := _key_of(target):
            prior = applied.setdefault(key, (set(), set()))
            if coverage(prior[1], region):
                report = v.error if certain and coverage(prior[0], region) == 2 else v.warning
                report(_PREFIX + "duplicate", "Repeated unused filter application to this LVS cell list", target)
            virtual_connect._remember(prior, region, certain)
