"""DRC connectivity optimization and PERC input netlist selection."""

from . import ast, device_layers, lvs_property_map, perc_property
from .command_dictionary import match_selector_command, match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _boundary as _statement, _name_end
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage


HYPER = ("DRC", "HYPER", "CONNECT")
NETLIST = ("PERC", "NETLIST")
HEADS = {HYPER, NETLIST}
_MODES = {HYPER: {"YES", "NO"}, NETLIST: {"LAYOUT", "SOURCE"}}
_SUFFIX = {"YES": "ALL", "LAYOUT": "ANNOTATED"}
_EXPECTED = {HYPER: "Expected YES or NO", NETLIST: "Expected LAYOUT or SOURCE"}
_OPTIONS = _MODES[HYPER] | _MODES[NETLIST] | set(_SUFFIX.values())


def _boundary(p, i, *, accept_mode=False):
    if not head(p, i, _OPTIONS):
        return _statement(p, i)
    # LAYOUT and SOURCE start commands only with a complete, unqualified head.
    hit = (match_selector_command if accept_mode else match_tokens)(p.tokens, i)
    if hit and p.tokens[hit[1]].raw not in {":", "::"} and not p._field_definition(hit[1]-1):
        return True
    return next_field_infix(p, i) and not _prefix_operation(p, i+1)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    key = tuple(words)
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if not _boundary(p, i, accept_mode=key == NETLIST):
        if not head(p, i, _MODES[key]):
            _issue(p, i, _EXPECTED[key])
        mode = p.tokens[i].value
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(mode, []), i))
        i = p._next_non_newline_index()
        if mode in _SUFFIX and head(p, i, {_SUFFIX[mode]}) and not _boundary(p, i):
            p.pos = i+1
            args.append(p._finish_node(ast.GeometryOption(_SUFFIX[mode], []), i))
            i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected option after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        yield "literal", option


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _EXPECTED[tuple(node.keywords)], node)


def _declares_properties(node, key):
    if key == lvs_property_map.INITIALIZE:
        return node.property_block is not None
    if key not in perc_property.HEADS:
        return False
    return any(isinstance(arg, (ast.TraceName, ast.StringLiteral)) for arg in node.arguments)


def finish(v, statements):
    seen = {key: set() for key in HEADS}
    devices, properties, opaque = set(), set(), set()
    possible_devices, possible_properties = set(), set()
    uses = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, (ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript, ast.ErrorNode)):
            opaque.add(region)
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        key = tuple(node.keywords)
        if key in HEADS:
            if certain:
                level = coverage(seen[key], region)
                if level:
                    (v.error if level == 2 else v.warning)(
                        "semantic.extraction_modes.duplicate", "Repeated " + " ".join(key), node)
                seen[key].add(region)
            if key == NETLIST and len(node.arguments) == 2:
                uses.append((node.arguments[1], region, certain))
        elif key == device_layers.ANNOTATE:
            (devices if certain else possible_devices).add(region)
        elif _declares_properties(node, key):
            (properties if certain else possible_properties).add(region)

    # Run-specific database requirements cannot be inferred from the netlist mode.
    for site, region, certain in uses:
        for providers, possible, code, requirement in (
            (devices, possible_devices, "annotation_devices", "LVS ANNOTATE DEVICES"),
            (properties, possible_properties, "annotation_properties", "PERC PROPERTY or LVS PROPERTY INITIALIZE"),
        ):
            level = coverage(providers, region)
            if level < 2:
                definite = certain and not level and not coverage(opaque, region) and not coverage(possible, region)
                (v.error if definite else v.warning)(
                    "semantic.perc." + code, "ANNOTATED requires " + requirement, site)
