"""Calibrated capacitance limits and single-sided gate fringe seeds."""

from . import ast, directive_scalars, pex_layer_map, rectangles
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .layer_fields import operand
from .layout_input_layers import _prefix_operation
from .measurement_fields import atom_end, head, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .offgrid import layer_type
from .pex_net_selectors import _name_end
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


PARAMETERS = ("PEX", "CAPACITANCE", "PARAMETERS")
FRINGE = ("PEX", "GATE", "FRINGE", "SINGLE")
HEADS = {PARAMETERS, FRINGE}
_ALIGN = "THICKNESS_ALIGN"
_KEYS = {"MAXWIDTH": 1, "MAXSPACING": 2, _ALIGN: 3}
_SIDES = {"BOTTOM", "TOP"}
_INVALID = "semantic.directive.invalid_value"


def _issue(p, i, message):
    if p.tokens[i].raw == "[" and p._segmenter.closing_bracket(i) is None:
        p.pos = i
        reject_bracket_field(p, "A capacitance field")
    # Use the same operand ownership for rejected fields as for valid ones.
    end = i
    while True:
        name = p.tokens[end].type in NAME_PART_TYPES
        tail = _name_end(p, end) if name else end + 1
        if name and p.tokens[tail].raw in {":", "::"}:
            tail += 1
        elif _boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or tail
        end = p._next_non_newline_index(tail)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _check_qualifier(p, i):
    # Definition lookahead can otherwise join a broken name to the next row.
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified name")
        for j in range(i, end, 2):
            if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
                _issue(p, j, "Unterminated name")
            if p.tokens[j].type == T.IDENT and "?" in p.tokens[j].raw:
                _issue(p, j, "Quote wildcard names")


def _peek(p):
    i = p._next_non_newline_index()
    _check_qualifier(p, i)
    return i


def _boundary(p, i, *, layer=False):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES and t.raw != "(":
        return directive_scalars.boundary(p, i)
    if p._field_definition(i) or (t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
                                  and p._field_starts_statement(i)
                                  and not (layer and t.value == "MASK" and not match_tokens(p.tokens, i))):
        return True
    op = atom_end(p, i)
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    seg = p._segmenter
    word = p.tokens[op].value
    arg = p._next_non_newline_index(op+1)
    if word == "COPY":
        return (not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
                or arg > op+1 and (seg.starts_line_statement_at(arg) or seg.starts_operation_at(arg)))
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "RECTANGLE":
        return rectangles.postfix(p, op+1)
    if (word in seg.config.measurement_ops or word == "AND") and p.tokens[arg].raw in seg.config.comparison_symbols:
        return True
    if word not in seg.config.infix_words and word not in {"WITH", "NET"}:
        return False
    # Count inputs after the full operator, not just NOT or INSIDE.
    kind, words, end = seg.expression_head(op)
    if kind == "primary" or not kind and word == "WITH":
        return False
    if words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    if kind in {"selection", "width", "neighbor"} or words == ("NOT", "ANGLE"):
        return p.tokens[p._next_non_newline_index(end)].raw in seg.config.comparison_symbols
    return not _prefix_operation(p, op)


def _reserved(p, i):
    _check_qualifier(p, i)
    if p.tokens[i].raw == "$":
        return directive_scalars.reserved(p, i)
    if p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i):
        # A rejected arithmetic RHS also needs the capacitance recovery boundary.
        _issue(p, p._next_non_newline_index(), "Expected a numeric capacitance limit")
    return False


def _scalar(p, key):
    i = _peek(p)
    if p.tokens[i].raw == "[" or p.tokens[i].type == T.STRING:
        _issue(p, i, key + " requires a numeric value")
    return directive_scalars.read(p, i, key, "a numeric value", _reserved)


def _parameters(p, args):
    previous = 0
    i = _peek(p)
    while not _boundary(p, i):
        if not head(p, i, _KEYS):
            _issue(p, i, "Unexpected field in PEX CAPACITANCE PARAMETERS")
        key = p.tokens[i].value
        if _KEYS[key] <= previous:
            _issue(p, i, "Repeated or out-of-order capacitance parameter")
        if key == _ALIGN and not previous:
            _issue(p, i, "Expected MAXWIDTH or MAXSPACING")
        previous = _KEYS[key]
        p.pos = i + 1
        if key == _ALIGN:
            j = _peek(p)
            if _boundary(p, j, layer=True) or not head(p, j, _SIDES):
                _issue(p, j, "Expected BOTTOM or TOP after THICKNESS_ALIGN")
            p.pos = j + 1
            value = p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j)
        else:
            value = _scalar(p, key)
        args.append(p._finish_node(ast.GeometryOption(key, [value]), i))
        i = _peek(p)
    if not previous:
        _issue(p, i, "Expected MAXWIDTH or MAXSPACING")


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    calibrated = tuple(words) == PARAMETERS
    args = []
    i = _peek(p)
    while not _boundary(p, i, layer=True):
        if p.tokens[i].type not in {T.IDENT, T.STRING} or calibrated and head(p, i, _KEYS):
            _issue(p, i, "Expected a calibrated layer name" if calibrated else "Expected a seed layer name")
        args.append(operand(p, i, tag=calibrated))
        if calibrated:
            _parameters(p, args)
            break
        i = _peek(p)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    calibrated = tuple(node.keywords) == PARAMETERS
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield ("literal" if calibrated else "layer"), arg
        elif arg.kind != _ALIGN:
            yield "scalar", arg.arguments[0]


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a layer name", node)
        return
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, arg in fields(node):
        if role == "scalar":
            v._validate_value(arg, scope, context="scalar")
            value = constant_number(arg, lookup=lookup, on_error=v.error)
            if value is not None and value <= 0:
                v.error(_INVALID, "Expected a positive capacitance limit", arg)
        elif not _text(arg):
            v.error(_INVALID, "Expected a nonempty layer name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", _text(arg), arg, scope, named=True)
            if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                v.error("semantic.pex.polygon", "Expected a polygon layer", arg)


def finish(v, statements):
    owners, seeds, mapped, connected = {}, {}, {}, {}
    uses = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.Device) and node.seed_layer:
            seeds.setdefault(ascii_name_key(node.seed_layer), set()).add(region)
        elif isinstance(node, ast.Connect) and not node.soft:
            for name in (*node.layers, node.via_layer):
                if name:
                    connected.setdefault(ascii_name_key(name), set()).add(region)
        elif isinstance(node, ast.Directive) and node.arguments:
            words = tuple(node.keywords)
            if words in pex_layer_map.HEADS:
                for role, arg in pex_layer_map.fields(node):
                    if role == "layer":
                        mapped.setdefault(ascii_name_key(_text(arg)), set()).add(region)
            elif words == FRINGE:
                uses.append((node, region, certain))
            elif words == PARAMETERS and certain:
                target = node.arguments[0]
                name = ascii_name_key(_text(target))
                if not name:
                    continue
                previous = owners.setdefault(name, set())
                if level := coverage(previous, region):
                    (v.error if level == 2 else v.warning)(
                        "semantic.pex.duplicate_cap_parameters", "Repeated limits for a calibrated layer", target)
                previous.add(region)

    # Providers may follow the use. Calibration profiles and correction tables
    # are external, unlike the physical names in the SVRF configuration.
    for node, region, certain in uses:
        for arg in node.arguments:
            name = ascii_name_key(_text(arg))
            if not name:
                continue
            for table, code, message in (
                (seeds, "device_seed", "Expected a DEVICE seed layer"),
                (mapped, "required_mapping", "Expected a physical layer in PEX MAP"),
                (connected, "lvs_layer", "Expected a conductor or via used by CONNECT"),
            ):
                level = coverage(table.get(name, ()), region)
                if level < 2:
                    (v.error if certain and not level else v.warning)("semantic.pex." + code, message, arg)
