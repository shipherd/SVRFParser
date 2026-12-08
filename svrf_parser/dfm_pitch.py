"""Polygon inputs and mandatory measurement fields of DFM PITCH."""

from . import ast
from .measurement_fields import argument, head, keep_infix_line, resume_before_field
from .offgrid import layer_lookup

OP = "DFM PITCH"
_MEASURES = ("MINWIDTH", "MINSPACE")
_AXES = {"HORIZONTAL", "VERTICAL"}
_FIELDS = set(_MEASURES) | _AXES


def parse(p, loc):
    layers = []
    for label in ("a design layer", "a region layer"):
        resume_before_field(p, 2-len(layers), _FIELDS)
        layers.append(argument(p, _FIELDS, OP, label, layer=True, keep_next=True))
    fields, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        missing = next((key for key in (*_MEASURES, "direction") if key not in seen), None)
        label = "HORIZONTAL or VERTICAL" if missing == "direction" else missing
        # A required direction can finish the operation before an outer OR/AND.
        direction = "direction" not in seen and head(p, i, _AXES)
        if not direction and keep_infix_line(p, i, OP, label):
            break
        if not head(p, i, _FIELDS):
            if missing:
                p._field_error(f"{OP} requires {label}", i)
            break
        key = p.tokens[i].value
        slot = key if key in _MEASURES else "direction"
        if slot in seen:
            p._field_error(f"{OP} repeats {slot}", i)
        p.pos = i + 1
        values = []
        if key in _MEASURES:
            resume_before_field(p, 1, _FIELDS)
            values.append(argument(p, _FIELDS, key, "a numeric value", numeric=True, keep_next=True))
        fields.append(p._finish_node(ast.GeometryOption(key, values), i))
        seen.add(slot)
    return ast.DRCOp(OP, layers, [], fields, **loc)


def validate(v, node, scope):
    kind = layer_lookup(v, scope)
    for layer in node.operands:
        if kind(layer) in {"edge", "error"}:
            v.error("semantic.dfm_pitch.layer_kind", "DFM PITCH requires a polygon layer", layer)
