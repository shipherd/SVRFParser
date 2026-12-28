"""Gate resistance selectors, connection factors and delta models."""

from . import ast
from .measurement_fields import argument, atom_end, head, scalar_end
from .name_syntax import SpelledName, name_from_span, spelled_name
from .offgrid import layer_type
from .pex_cgate import _boundary as _gate_boundary, _issue, _name_end
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "EXTRACT", "RGATE")}
_FACTORS = {"SINGLE", "DOUBLE"}
_SIGNS = {"NEGATIVE", "POSITIVE"}
_DELTA = _SIGNS | {"DELTA"}
_MODES = _SIGNS | {"NO"}
_KEYS = _FACTORS | _MODES | {"ALL", "DELTA", "VGDELTA"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    if not _gate_boundary(p, i, required=True):
        return False
    return p.tokens[i].raw != "(" or not _prefix_operation(p, atom_end(p, i))


def _name(p, i):
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    p.pos = end
    if end == i+1 and p.tokens[i].type == T.STRING:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _flag(p, i):
    p.pos = i+1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _scalar(p, i, factor):
    tail = None
    if p.tokens[i].type == T.IDENT:
        tail = _name_end(p, i)
        if p.tokens[tail].raw in {":", "::"}:
            _issue(p, tail, "Incomplete qualified name")
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric RGATE operand")
    if end == tail:
        return _name(p, i)
    quoted = False
    for j in range(i+1, end):
        t = p.tokens[j]
        if t.type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"} and _reserved(p, j):
            _issue(p, i, "Expected a numeric RGATE operand")
        quoted |= t.type == T.STRING
    # Retain additive terms up to, but not including, a separately signed scale.
    value = argument(p, _KEYS, "RGATE", "a numeric operand", numeric=True, bp=36 if factor else 35)
    while factor:
        j = p._next_non_newline_index()
        t = p.tokens[j]
        if t.raw not in {"+", "-"} or (
                (p.tokens[j-1].type == T.NEWLINE or p.tokens[j-1].end_offset < t.offset)
                and t.end_offset == p.tokens[j+1].offset):
            break
        p.pos = j+1
        right = argument(p, _KEYS, "RGATE", "a numeric operand", numeric=True, bp=36)
        value = p._finish_node(ast.BinaryOp(t.raw, value, right), i)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while not _boundary(p, i):
        if head(p, i, _KEYS):
            if not args and p.tokens[i].value == "ALL":
                args.append(_flag(p, i))
                i = p._next_non_newline_index()
            break
        if p.tokens[i].type not in {T.IDENT, T.STRING}:
            _issue(p, i, "Expected a gate layer name")
        args.append(_name(p, i))
        i = p._next_non_newline_index()
    if not args:
        _issue(p, i, "Expected ALL or a gate layer name")

    # DELTA and its polarity are independently optional. A polarity without
    # DELTA opens the same slot, not a second model.
    remaining = _FACTORS | _DELTA | {"VGDELTA"}
    while head(p, i, remaining) and not _boundary(p, i):
        key = p.tokens[i].value
        if key in _DELTA:
            remaining.difference_update(_DELTA)
        else:
            remaining.remove(key)
        p.pos = i+1
        j = p._next_non_newline_index()
        values = []
        if key in _FACTORS:
            if not head(p, j, _KEYS) and not _boundary(p, j):
                values.append(_scalar(p, j, "DELTA" not in remaining))
                j = p._next_non_newline_index()
        elif (key not in _SIGNS and head(p, j, _MODES if key == "VGDELTA" else _SIGNS)
              and not _boundary(p, j)):
            values.append(_flag(p, j))
            j = p._next_non_newline_index()
        if key == "VGDELTA":
            remaining.clear()
        elif "DELTA" not in remaining and not head(p, j, _KEYS) and not _boundary(p, j):
            values.append(_scalar(p, j, False))
            remaining.intersection_update({"VGDELTA"})
            j = p._next_non_newline_index()
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
        i = j
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX EXTRACT RGATE")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg
        else:
            for child in arg.arguments:
                if not isinstance(child, ast.GeometryOption):
                    yield "scalar", child


def validate(v, node, scope):
    options = {a.kind for a in node.arguments if isinstance(a, ast.GeometryOption)}
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            name = arg.name if isinstance(arg, ast.LayerRef) else arg.value
            if not name:
                v.error(_INVALID, "Expected a nonempty gate layer name", arg)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
                if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                    v.error("semantic.pex.polygon", "Expected a polygon layer", arg)
            continue
        for index, value in enumerate(arg.arguments):
            if isinstance(value, ast.GeometryOption):
                continue
            scale = arg.kind in _DELTA or index == 1
            v._validate_value(value, scope, context="scalar")
            x = constant_number(value, lookup=lookup, on_error=v.error)
            if scale and x is not None and x >= 0:
                v.error(_INVALID, "Expected a negative RGATE scale", value)
            # Explicit factors can belong to DELTA alongside a separate VGDELTA mode.
            if "VGDELTA" in options and (scale or options.isdisjoint(_DELTA)):
                v.error("semantic.directive.argument_shape", "Unexpected numeric field with VGDELTA", value)


def finish(v, statements):
    seeds, gates = set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        if node.keywords == ["RESISTANCE", "DEVICE_SEED"]:
            seeds.add(region)
        elif tuple(node.keywords) in HEADS:
            gates.append((node, region))
    if not seeds:
        return
    for node, region in gates:
        if level := coverage(seeds, region):
            (v.error if level == 2 else v.warning)(
                "semantic.pex.rgate_device_seed", "PEX EXTRACT RGATE conflicts with RESISTANCE DEVICE_SEED", node)
