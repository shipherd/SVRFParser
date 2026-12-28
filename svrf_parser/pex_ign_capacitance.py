"""Capacitance exclusions for conductors, vias and devices."""

from . import ast, pex_layer_map
from .exceptions import ParseError
from .layout_cell_lists import local_owner, name_value, valid_name
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span, spelled_name
from .offgrid import layer_type
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


BASE = ("PEX", "IGNORE", "CAPACITANCE")
VIANAME = (*BASE, "VIANAME")
HEADS = {BASE, VIANAME}
_CELLS = {"CELL", "CELL_LIST"}
_PLAIN = {"FRINGE", "PLATE"}
_EFFECTS = _PLAIN | {"ALL", "NEARBODY", "COUPLING", "DEVICE", "INTRINSIC", "GLOBAL"}
_KEYS = _EFFECTS | _CELLS | {"ENDCAP", "CFINTRINSIC", "SUBSTRATE", "VIA", "VIANAME"}


def _boundary(p, i, *, required=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if not next_field_infix(p, i):
        return False
    # A required name can precede a complete prefix operation on the same row.
    if required:
        op = atom_end(p, i)
        right = atom_end(p, p._next_non_newline_index(op+1))
        if (p._field_starts_statement(op) and right is not None
                and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _take(p, args, keys):
    i = p._next_non_newline_index()
    if head(p, i, keys) and not next_field_infix(p, i):
        key = p.tokens[i].value
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(key, []), i))
        return key
    return None


def _prefix(p, args):
    """Select the operand grammar from the ordered effect flags."""
    effect = _take(p, args, _EFFECTS)
    if effect == "GLOBAL":
        intrinsic = _take(p, args, {"INTRINSIC"})
        if not _take(p, args, {"ALL"}):
            _issue(p, p._next_non_newline_index(), "Expected ALL after GLOBAL or GLOBAL INTRINSIC")
        if intrinsic:
            return "mixed"
    if effect in {"ALL", "GLOBAL"}:
        _take(p, args, {"SUBSTRATE"})
        return "mixed"
    if effect == "INTRINSIC":
        if _take(p, args, {"ALL"}):
            return "mixed"
        if not _take(p, args, _PLAIN):
            _issue(p, p._next_non_newline_index(), "Expected ALL, FRINGE or PLATE after INTRINSIC")
        _take(p, args, {"GLOBAL"})
        return "layers"
    if not effect:
        _issue(p, p._next_non_newline_index(), "Expected a capacitance effect")
    _take(p, args, {"GLOBAL"})
    if effect in _PLAIN:
        return "pair"
    if effect in {"COUPLING", "DEVICE"}:
        _take(p, args, {"INTRINSIC"})
    if effect == "DEVICE":
        endcap = _take(p, args, {"ENDCAP"})
        cf = _take(p, args, {"CFINTRINSIC"})
        return "marker" if endcap or cf else "device"
    return "mixed"


def _name(p, *, cell=None, required=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    end = i+1
    # A dangling qualifier must not attach a definition from the next line.
    if t.type in {T.IDENT, T.STRING}:
        while p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _issue(p, end, "Expected a qualified name")
            end += 2
    if _boundary(p, i, required=required):
        return None
    if t.type not in {T.IDENT, T.STRING} or head(p, i, _KEYS):
        _issue(p, i, "Expected a name in PEX IGNORE CAPACITANCE")
    if t.type == T.STRING and end == i+1:
        value = ast.StringLiteral(t.value)
    elif cell:
        end = max(end, p._compact_field_end(i))
        raw = "".join(token.raw for token in p.tokens[i:end])
        value = ast.TraceName(raw) if cell == "CELL" else ast.LayerRef(raw)
    else:
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name_from_span(p.tokens, i, end)))
    p.pos = end
    return p._finish_node(value, i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    # DEVICE also starts a standalone statement. Only claim it in effect position.
    if tuple(words) == VIANAME:
        mode = "vianame"
    elif _boundary(p, i) and not (head(p, i, {"DEVICE"}) and not head(p, i+1, {"LAYER"})
                                  and not next_field_infix(p, i)):
        return ast.Directive(words, args, **p._loc(start))
    else:
        mode = _prefix(p, args)
    minimum = 2 if mode in {"pair", "marker", "device"} else 1
    first = len(args)
    while True:
        i = p._next_non_newline_index()
        if mode == "mixed" and head(p, i, {"VIA"}) and not next_field_infix(p, i):
            p.pos = i+1
            pair = []
            for _ in range(2):
                item = _name(p, required=True)
                if item is None:
                    _issue(p, p._next_non_newline_index(), "Expected a layer name")
                pair.append(item)
            args.append(p._finish_node(ast.GeometryOption("VIA", pair), i))
        elif mode == "device" and head(p, i, _CELLS) and not next_field_infix(p, i):
            if len(args) == first:
                _issue(p, i, "Expected a device layer before the cell scope")
            p.pos = i+1
            key = p.tokens[i].value
            names = []
            while (item := _name(p, cell=key, required=not names)) is not None:
                names.append(item)
            if not names:
                _issue(p, p._next_non_newline_index(), "Expected a name after " + key)
            args.append(p._finish_node(ast.GeometryOption(key, names), i))
            break
        elif (item := _name(p, required=len(args)-first < minimum)) is not None:
            args.append(item)
        else:
            if args and len(args) - first < minimum:
                _issue(p, i, "Missing layer in PEX IGNORE CAPACITANCE")
            break
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg
        else:
            for child in arg.arguments:
                yield ("layer" if arg.kind == "VIA" else "literal"), child


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    for role, arg in fields(node):
        if role == "literal" and node.arguments[-1].kind == "CELL_LIST":
            name, namespace = name_value(arg), local_owner(arg, scope)
            if namespace is None and not valid_name(name):
                v.error("semantic.cell_list.list_name", "Invalid layout cell list name", arg)
            elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
                v.cell_lists.use(arg, name, scope.branch_path, "semantic.cell_list.", namespace=namespace)
            continue
        name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                v.error("semantic.pex.polygon", "Expected a polygon layer", arg)


def finish(v, statements):
    mapped, elayers, possible_elayers, uses = {}, set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == ("PEX", "MAP"):
            for role, arg in pex_layer_map.fields(node):
                if role == "layer":
                    mapped.setdefault(ascii_name_key(name_value(arg)), set()).add(region)
        elif words == ("PEX", "ELAYER") and args:
            (elayers if certain else possible_elayers).add(region)
        elif words == BASE and args:
            uses.append((node, region, certain))
    for node, region, certain in uses:
        level = coverage(elayers, region)
        if level or coverage(possible_elayers, region):
            (v.error if certain and level == 2 else v.warning)(
                "semantic.pex.elayer_conflict", "PEX IGNORE CAPACITANCE conflicts with PEX ELAYER", node)
        args = node.arguments
        if not any(isinstance(arg, ast.GeometryOption) and arg.kind == "GLOBAL" for arg in args):
            continue
        # The final marker delimits the device; it is not a mapped target.
        marker = args[-1] if args[0].kind == "DEVICE" else None
        for role, arg in fields(node):
            if role == "layer" and arg is not marker and name_value(arg):
                level = coverage(mapped.get(ascii_name_key(name_value(arg)), ()), region)
                if level < 2:
                    (v.error if certain and not level else v.warning)(
                        "semantic.pex.required_mapping", "Expected a physical layer in PEX MAP", arg)
