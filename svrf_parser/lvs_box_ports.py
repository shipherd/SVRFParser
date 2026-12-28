"""Black-box port layers and the high-short port preservation switch."""

from . import ast
from .exceptions import ParseError
from .layout_input_layers import _postfix
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, layer_operand_key, name_from_span, original_layer_key, spelled_name
from .numeric_expression import valid_layer_literal
from .offgrid import layer_type
from .pex_net_selectors import _boundary as _statement, _name_end
from .preprocessor_guards import (
    compatible, configuration_rows, coverage, coverage_excluding, guaranteed, split_query,
)
from .rule_groups import closed_string
from .semantic_connect_layers import ConnectivityLayers
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

BLACK = ("LVS", "BLACK", "BOX", "PORT")
PRESERVE = ("LVS", "PRESERVE", "BOX", "PORTS")
HEADS = {BLACK, PRESERVE}
_PREFIX = "semantic.lvs_box."
_LABELS = ("a port layer", "a text layer name", "an interconnect layer")


def _prefix_operation(p, op):
    # Count operands after the entire head, not after the first word of NOT INTERACT.
    if not p._field_starts_statement(op):
        return False
    kind, _, end = p._segmenter.expression_head(op)
    left = p._next_non_newline_index(end if kind else op+1)
    if p.tokens[op].value == "NOT" and head(p, left, p._segmenter.config.prefix_boolean_ops):
        left = p._next_non_newline_index(left+1)
    right = atom_end(p, left)
    if right is None or right == left+1 and p._field_starts_statement(left):
        return False
    comparison = p.tokens[p._next_non_newline_index(right)].raw in p._segmenter.config.comparison_symbols
    if kind in {"selection", "width"}:
        return comparison
    if p.tokens[op].value == "AND" and comparison:
        return True
    end = atom_end(p, right)
    return (end is not None and not p._field_definition(right)
            and (end > right+1 or not (p._field_starts_statement(right)
                                       or head(p, right, p._segmenter.config.modifier_starters))))


def _boundary(p, i, *, last=False):
    if _statement(p, i, wrap=True):
        if not last or not next_field_infix(p, i) or p._field_definition(i):
            return True
        op = atom_end(p, i)
        return (op == i+1 and p._field_starts_statement(i)) or not _prefix_operation(p, op)

    # A postfix operation can start with a layer even without an infix RHS.
    op = atom_end(p, i)
    if op is None:
        return False
    if head(p, op, {"COPY"}) and p.tokens[op+1].type == T.NEWLINE:
        arg = p._next_non_newline_index(op+1)
        if p._starts_line_statement_at(arg):
            return True
    return _postfix(p, op)


def _error(p, i, message):
    if p.tokens[i].raw == "[" and p._segmenter.closing_bracket(i) is None:
        p.pos = i
        reject_bracket_field(p, "An LVS box port field")
    # Stop at the same operation boundaries as the normal field reader.
    end = i
    while not _boundary(p, end, last=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end, wrap=True)
        else:
            end = atom_end(p, end) or end + 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _layers(p):
    args = []
    for index, label in enumerate(_LABELS):
        i = p._next_non_newline_index()
        t = p.tokens[i]
        # Only the last field can immediately precede a complete prefix operation.
        if _boundary(p, i, last=index == 2):
            break
        end = i + 1
        if t.type in {T.IDENT, T.STRING}:
            end = _name_end(p, i, wrap=True)
            if p.tokens[end].raw in {":", "::"}:
                _error(p, end, "Expected a qualified layer name")
            for j in range(i, end):
                if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
                    _error(p, j, "Unterminated layer name")
                if p.tokens[j].type == T.IDENT and "?" in p.tokens[j].raw:
                    _error(p, j, "Quote wildcard layer names")
            if t.type == T.STRING and end == i+1:
                layer = ast.StringLiteral(t.value)
            else:
                name = name_from_span(p.tokens, i, end)
                layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        elif index != 1 and (t.type == T.NUMBER or t.raw in {"+", "-"} and p.tokens[end].type == T.NUMBER):
            if t.type != T.NUMBER:
                end += 1
            value = p.tokens[end-1].value
            layer = ast.NumberLiteral(-value if t.raw == "-" else value)
        else:
            _error(p, i, "Expected " + label + " in LVS BLACK BOX PORT")
        p.pos = end
        args.append(p._finish_node(layer, i))
    return args


def _option(p, i, choices):
    return head(p, i, choices) and p.tokens[p._next_non_newline_index(i+1)].raw not in {":", "::"}


def _preserve(p):
    i = p._next_non_newline_index()
    if not _option(p, i, {"YES", "NO"}) or _boundary(p, i, last=True):
        _error(p, i, "Expected YES or NO in LVS PRESERVE BOX PORTS")
    value = p.tokens[i].value
    p.pos = i + 1
    args = [p._finish_node(ast.GeometryOption(value, []), i)]
    i = p._next_non_newline_index()
    if value == "YES" and _option(p, i, {"TRANSFORM"}) and not _boundary(p, i):
        j = p._next_non_newline_index(i+1)
        if not _option(p, j, {"ALSO"}) or _boundary(p, j, last=True):
            _error(p, j, "Expected ALSO after TRANSFORM")
        p.pos = j + 1
        args.append(p._finish_node(ast.GeometryOption("TRANSFORM ALSO", []), i))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = _layers(p) if tuple(words) == BLACK else _preserve(p)
    i = p._next_non_newline_index()
    if not _boundary(p, i, last=tuple(words) == PRESERVE):
        _error(p, i, "Unexpected field in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if tuple(node.keywords) != BLACK:
        return
    if len(node.arguments) < 3:
        v.error("semantic.directive.missing_argument", "LVS BLACK BOX PORT requires three layers", node)
        return
    for index, layer in enumerate(node.arguments):
        if isinstance(layer, ast.NumberLiteral):
            validate_original_operand(v, layer, scope, "LVS BLACK BOX PORT", _PREFIX)
            continue
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error(_PREFIX + "name", "Expected a nonempty layer name", layer)
            continue
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if index == 1:
            validate_original_operand(v, layer, scope, "LVS BLACK BOX PORT", _PREFIX)
        elif layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error(_PREFIX + "polygon", "Expected a polygon layer in LVS BLACK BOX PORT", layer)


def _port_key(layer):
    if not isinstance(layer, ast.NumberLiteral):
        return layer_operand_key(layer)
    if valid_layer_literal(layer):
        return original_layer_key(int(layer.value))
    return None


def _map_target(key, region, targets, aliases):
    seen = set()
    while key not in seen:
        if key in targets:
            return key, None
        seen.add(key)
        for source, owner in aliases.get(key, ()):
            if not compatible(owner, region):
                continue
            if not guaranteed(owner, region):
                return None, owner
            key = source
            break
        else:
            break
    return None, None


def _check_shared_map(v, args, region, layers, targets, aliases):
    port, text, _ = args
    a, b = layers.find(_port_key(port)), layers.find(_port_key(text))
    budget = 128

    def levels(query, depth):
        nonlocal budget
        first, choice = _map_target(a, query, targets, aliases)
        if first is not None:
            second, choice = _map_target(b, query, targets, aliases)
            if first == second:
                geometry, labels = targets[first]
                return coverage_excluding(labels, geometry, query), coverage_excluding(geometry, labels, query)

        # Refine only undecided declarations on the operand paths, never unrelated switches.
        if choice is None or not budget or depth == 32:
            return 0, 0
        budget -= 1
        lo, hi = split_query(query, choice)
        return tuple(x if x == y else 1 for x, y in zip(levels(lo, depth+1), levels(hi, depth+1)))

    for site, kind, level in zip((port, text), ("DATATYPE", "TEXTTYPE"), levels(region, 0)):
        if level:
            (v.error if level == 2 else v.warning)(
                _PREFIX + "shared_map", "Shared port and text target requires a " + kind + " mapping", site)


def check_lvs_box_ports(v, statements):
    """Check deck-wide policies after all connections and aliases are available."""
    guards = v.symbol_table.guards
    seen, uses = set(), []
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == PRESERVE:
            level = coverage(seen, region)
            if level:
                (v.error if level == 2 else v.warning)(
                    _PREFIX + "duplicate_preserve_ports", "LVS PRESERVE BOX PORTS may appear only once", node)
            seen.add(region)
        elif words == BLACK and len(node.arguments) == 3:
            uses.append((node.arguments, region))
    if not uses:
        return

    layers = ConnectivityLayers(guards.root)
    links, maps, opaque = [], [], set()
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or isinstance(node, (ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript, ast.ErrorNode)):
            opaque.add(region)
        elif isinstance(node, ast.LayerDef):
            layers.alias(node, region)
        elif isinstance(node, ast.LayerAssignment):
            layers.copies.assignment(node, region)
        elif isinstance(node, ast.Connect):
            links.append((node, region))
        elif isinstance(node, ast.LayerMap) and 0 <= node.internal_num <= 1048575:
            maps.append((node, region))
    # Follow definitions toward their original numbers, not COPY projections.
    aliases = {}
    if maps:
        for name, source, owner in layers.aliases:
            name, source = layers.find(name), layers.find(source)
            if name != source:
                aliases.setdefault(name, []).append((source, owner))
    layers.prepare(opaque)
    targets = {}
    for node, region in maps:
        key = layers.find(original_layer_key(node.internal_num))
        targets.setdefault(key, (set(), set()))[node.map_type == "TEXTTYPE"].add(region)
    for node, region in links:
        # Unlike an SCONNECT upper-layer check, any participating layer counts.
        keys = layers.inputs(node, region)
        for key in keys if node.via_layer is not None else keys[:-1]:
            if key is None:
                layers.unknown[0].add(region)
            else:
                layers.participants[0].setdefault(key, set()).add(region)
    for args, region in uses:
        if targets and not coverage(opaque, region):
            _check_shared_map(v, args, region, layers, targets, aliases)
        layer = args[2]
        key = _port_key(layer)
        if key is None:
            continue
        level = layers.status(layers.find(key), region)
        if not level:
            v.error(_PREFIX + "not_connected", "Interconnect layer requires CONNECT or SCONNECT", layer)
        elif level == 1:
            v.warning(_PREFIX + "conditional", "Interconnect layer is not connected on every branch", layer)
