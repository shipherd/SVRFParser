"""Global nets, LVS layer mappings and MOSFET property swaps."""

from . import ast
from .lexer import Lexer
from .name_syntax import NAME_PART_TYPES, ascii_name_key, matches_name, name_from_span
from .pex_net_selectors import EXCLUDE, _issue, _name_end, _net_boundary
from .pex_netlist import NETLIST
from .pex_netlist_comments import SIMPLE
from .numeric_expression import valid_layer_literal
from .pex_slots import _name as _layer_name
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .rule_groups import closed_string
from .tokens import TokenType as T


GLOBAL = (*NETLIST, "GLOBAL", "NETS")
GROUND = (*NETLIST, "GROUNDLAYER")
MOSFET = (*NETLIST, "MOSFET", "PROPERTY")
VIA = (*NETLIST, "VIA", "DEVICE")
HEADS = {GLOBAL, GROUND, MOSFET, VIA}
_VIA_FORMATS = {"DSPF", "HSPICE", "SPECTRE", "ELDO"}
_DEFAULT_SWAPS = (("AD", "AS"), ("PD", "PS"), ("NRD", "NRS"), ("RDC", "RSC"))
_SHAPE = "semantic.directive.argument_shape"


def _layer(head, index):
    return head in (GROUND, VIA) and index % 2 == 0


def _field(p, i, head, layer):
    def issue(index, message):
        _issue(p, index, message, wrap=True, net_list=True)

    t = p.tokens[i]
    if layer and (t.type == T.NUMBER or t.raw in {"+", "-"}):
        j = i if t.type == T.NUMBER else p._next_non_newline_index(i+1)
        if p.tokens[j].type != T.NUMBER or j != i and _net_boundary(p, j, True):
            issue(i, "Expected an original layer number")
        p.pos = j + 1
        value = p.tokens[j].value
        return p._finish_node(ast.NumberLiteral(-value if t.raw == "-" else value), i)

    # Net numbers, including numeric qualifiers, are spellings just as in EXTRACT.
    if t.type not in NAME_PART_TYPES or t.type == T.NUMBER and head not in (GLOBAL, GROUND):
        issue(i, "Expected a netlist name")
    end = _name_end(p, i, wrap=True)
    if p.tokens[end].raw in {":", "::"}:
        issue(end, "Incomplete qualified name")
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            issue(j, "Unterminated name")
        if part.type == T.IDENT and "?" in part.raw:
            issue(j, "Quote wildcard names")
    if layer or t.type == T.STRING and end == i+1:
        return _layer_name(p, i, end)
    p.pos = end
    spelling = "".join(part.raw for part in p.tokens[i:end] if part.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(spelling), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    head = tuple(words)
    args = []
    while not _net_boundary(p, i := p._next_non_newline_index(), True):
        args.append(_field(p, i, head, _layer(head, len(args))))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    head = tuple(node.keywords)
    for i, arg in enumerate(node.arguments):
        yield ("layer" if _layer(head, i) else "literal"), arg


def _name(arg):
    name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
    # Only TraceName retains the quotes around individual name components.
    if isinstance(arg, ast.TraceName) and ('"' in name or "'" in name):
        tokens = Lexer(name).tokens()
        name = name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)
    return ascii_name_key(name)


def validate(v, node, scope):
    head, args = tuple(node.keywords), node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected a netlist argument", node)
    elif len(args) % 2:
        if head in (GROUND, VIA):
            v.error(_SHAPE, "Expected a name for each LVS layer", node)
        elif head == MOSFET:
            v.warning(_SHAPE, "Unpaired MOSFET property", args[-1])
    # As in PEX MAP, LVS layers may come from the extraction database.
    for arg in args:
        if isinstance(arg, ast.NumberLiteral) and not valid_layer_literal(arg):
            v.error("semantic.pex.layer_number", "Original layer number must be an integer from 0 to 1048575", arg)
        elif isinstance(arg, ast.StringLiteral) and not arg.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)


def _bind(v, mappings, head, key, target, site, region):
    owners = mappings.setdefault((head, key), set())
    level = coverage((r for other, r in owners if other != target), region)
    if level:
        if head == MOSFET:
            v.warning("semantic.pex.property_pair", "MOSFET property already has a different partner", site)
        else:
            (v.error if level == 2 else v.warning)(
                "semantic.pex.netlist_map_conflict", "Conflicting mappings for one LVS layer", site)
    owners.add((target, region))


def _pairs(v, mappings, head, args, region):
    for first, second in zip(args[::2], args[1::2]):
        if isinstance(first, ast.NumberLiteral):
            if not valid_layer_literal(first):
                continue
            key = first.value
        else:
            key = _name(first)
        target = _name(second)
        if key == "" or not target:
            continue
        if head == MOSFET:
            if key == target:
                v.warning("semantic.pex.property_pair", "A property cannot swap with itself", second)
                continue
            _bind(v, mappings, head, target, key, second, region)
        _bind(v, mappings, head, key, target, first, region)


def _exclude(exact, patterns, args, region):
    recursive = False
    for arg in args:
        if isinstance(arg, ast.GeometryOption):
            recursive |= arg.kind == "RECURSIVE"
            continue
        name = _name(arg)
        path, sep, leaf = name.rpartition("/")
        if "?" in path or recursive and sep:
            continue
        if "?" in leaf:
            patterns.setdefault(None if recursive else path + sep, []).append((leaf, region))
        else:
            exact.setdefault((recursive, name), set()).add(region)


def _check_global(v, exact, patterns, arg, region):
    name = _name(arg)
    if not name:
        return
    path, sep, leaf = name.rpartition("/")
    owners = set(exact.get((False, name), ()))
    owners.update(exact.get((True, leaf), ()))
    for prefix in (path + sep, None):
        owners.update(r for pattern, r in patterns.get(prefix, ()) if matches_name(pattern, leaf, "?"))
    level = coverage(owners, region)
    if level < 2:
        (v.warning if level else v.error)(
            "semantic.pex.global_exclude", "Global net must be selected by PEX EXTRACT EXCLUDE", arg)


def finish(v, statements):
    guards = v.symbol_table.guards
    exact, patterns, mappings = {}, {}, {}
    for drain, source in _DEFAULT_SWAPS:
        mappings[MOSFET, drain] = {(source, guards.root)}
        mappings[MOSFET, source] = {(drain, guards.root)}
    outputs, via_formats, layout, other = set(), set(), set(), set()
    requests = []
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        head, args = tuple(node.keywords), node.arguments
        if head == EXCLUDE:
            _exclude(exact, patterns, args, region)
        elif head in {NETLIST, SIMPLE} and isinstance(args[0], ast.AstNode):
            fmt = 2 if isinstance(args[0], ast.GeometryOption) else 1
            outputs.add(region)
            if args[fmt].kind in _VIA_FORMATS:
                via_formats.add(region)
            for option in args[fmt+1:]:
                if option.kind in {"LAYOUTNAMES", "LAYOUT"}:
                    layout.add(region)
                elif option.kind in {"SOURCENAMES", "SOURCE", "SOURCEBASED", "SCHEMATICONLY"}:
                    other.add(region)
        elif head in HEADS:
            if head != GLOBAL:
                _pairs(v, mappings, head, args, region)
            if head == GLOBAL or head in (MOSFET, VIA) and len(args) >= 2:
                requests.append((node, region))

    for node, region in requests:
        head = tuple(node.keywords)
        if head == GLOBAL:
            for arg in node.arguments:
                _check_global(v, exact, patterns, arg, region)
        elif head == VIA:
            if level := coverage_excluding(outputs, via_formats, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.via_device_format", "Netlist format does not support via devices", node)
        elif level := coverage_excluding(layout, other, region):
            (v.error if level == 2 else v.warning)(
                "semantic.pex.mosfet_names", "MOSFET property swaps conflict with LAYOUTNAMES", node)
