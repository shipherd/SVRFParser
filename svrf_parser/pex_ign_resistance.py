"""Layer, via and device resistance exclusions."""

from . import ast, pex_layer_map
from .layout_cell_lists import local_owner, name_value, valid_name
from .measurement_fields import head
from .name_syntax import ascii_name_key, name_from_span, spelled_name
from .pex_net_selectors import _boundary, _issue, _name_end
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


IGNORE = ("PEX", "IGNORE", "RESISTANCE")
DEVICE = IGNORE + ("DEVICE",)
HEADS = {IGNORE, DEVICE}
_CELLS = {"CELL", "CELL_LIST"}
_VIAS = {"VIA", "VIANAME"}
_KEYS = _CELLS | _VIAS | {"GLOBAL", "INDIE", "EXCEPT"}


def _peek(p):
    i = p._next_non_newline_index()
    if _boundary(p, i):
        return i, None
    return i, p.tokens[i].value if head(p, i, _KEYS) else "NAME"


def _name(p, i, kind):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a name in PEX IGNORE RESISTANCE")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    if kind == "CELL" and t.type == T.IDENT:
        end = max(end, p._compact_field_end(i))
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated name")
        if part.raw in {"*", "?"} or part.type == T.IDENT and "?" in part.raw:
            _issue(p, j, "Quote wildcard names")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        value = ast.StringLiteral(t.value)
    elif kind == "LAYER":
        name = name_from_span(p.tokens, i, end)
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    else:
        raw = "".join(part.raw for part in p.tokens[i:end])
        # Layout cell lists use the original list spelling for lookup.
        value = ast.LayerRef(raw) if kind == "CELL_LIST" else ast.TraceName(raw)
    return p._finish_node(value, i)


def _names(p, kind):
    names = []
    i, key = _peek(p)
    while key == "NAME":
        names.append(_name(p, i, kind))
        i, key = _peek(p)
    if not names:
        _issue(p, i, "Expected a layer name" if kind == "LAYER" else "Expected a name after " + kind)
    return names


def _named_option(p, i, key):
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(key, _names(p, key)), i)


def _via(p, start, *, device):
    p.pos = start + 1
    pair = []
    for _ in range(2):
        i, key = _peek(p)
        if key != "NAME":
            _issue(p, i, "Expected two layers after VIA")
        pair.append(_name(p, i, "LAYER"))
    if not device:
        i, key = _peek(p)
        if key == "VIANAME":
            pair.append(_named_option(p, i, key))
    return p._finish_node(ast.GeometryOption("VIA", pair), start)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    device = tuple(words) == DEVICE
    args = []
    i, key = _peek(p)
    if not device and key in _VIAS:
        # A standalone VIANAME can also precede a pair or follow its name filter.
        while key in _VIAS:
            args.append(_via(p, i, device=False) if key == "VIA" else _named_option(p, i, key))
            i, key = _peek(p)
    else:
        for flag in ("GLOBAL", "EXCEPT" if device else "INDIE"):
            if key == flag:
                p.pos = i + 1
                args.append(p._finish_node(ast.GeometryOption(key, []), i))
                i, key = _peek(p)
        layers = _names(p, "LAYER")
        bare_pins = not args and len(layers) >= 2
        args.extend(layers)
        i, key = _peek(p)
        if device:
            bare_pins = bare_pins and key != "VIA"
            while key == "VIA":
                args.append(_via(p, i, device=True))
                i, key = _peek(p)
            if key in _CELLS:
                args.append(_named_option(p, i, key))
                i, key = _peek(p)
            elif not bare_pins:
                # Only the unmodified pin-layer list can end in a bare marker.
                _issue(p, i, "Expected CELL, CELL_LIST or a device marker layer")
    if key is not None:
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg
            continue
        if arg.kind == "VIA":
            for layer in arg.arguments[:2]:
                yield "layer", layer
            if len(arg.arguments) == 2:
                continue
            arg = arg.arguments[2]
        for name in arg.arguments:
            yield "literal", name


def validate(v, node, scope):
    cell_lists = isinstance(node.arguments[-1], ast.GeometryOption) and node.arguments[-1].kind == "CELL_LIST"
    for role, field in fields(node):
        if role == "layer":
            name = name_value(field)
            if name:
                v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)
            else:
                v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", field)
        elif cell_lists:
            name, namespace = name_value(field), local_owner(field, scope)
            if namespace is None and not valid_name(name):
                v.error("semantic.cell_list.list_name", "Invalid layout cell list name", field)
            elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
                v.cell_lists.use(field, name, scope.branch_path, "semantic.cell_list.", namespace=namespace)
        elif isinstance(field, ast.StringLiteral) and not field.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", field)


def finish(v, statements):
    mapped, uses = {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in pex_layer_map.HEADS:
            for role, field in pex_layer_map.fields(node):
                if role == "layer":
                    mapped.setdefault(ascii_name_key(name_value(field)), set()).add(region)
        elif words in HEADS and isinstance(args[0], ast.GeometryOption) and args[0].kind == "GLOBAL":
            uses.append((args, region, certain))
    for args, region, certain in uses:
        # GLOBAL expands the physical layer list, not the endpoints of VIA pairs.
        for arg in args:
            if isinstance(arg, ast.GeometryOption) or not name_value(arg):
                continue
            level = coverage(mapped.get(ascii_name_key(name_value(arg)), ()), region)
            if level < 2:
                report = v.error if certain and not level else v.warning
                report("semantic.pex.required_mapping", "GLOBAL requires a physical layer in PEX MAP", arg)
