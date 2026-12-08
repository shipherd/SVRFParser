"""DFM array orientation and per-axis size and spacing constraints."""

from . import ast
from .measurement_fields import argument, bounds, check_interval, head, phrase
from .scalar_values import constant_number

OP = "DFM ARRAY REGION"
_AXES = {"SIZEX", "SIZEY", "STEPX", "STEPY"}
_FIELDS = _AXES | {"EXACT", "HORIZONTAL", "VERTICAL"}


def parse(p, loc):
    layer = argument(p, _FIELDS, OP, "an input layer", layer=True)
    fields = []
    while True:
        i = p._next_non_newline_index()
        if not head(p, i, _FIELDS) or i != p.pos and p._segmenter.starts_infix_line(i):
            break
        word = p.tokens[i].value
        p.pos = i + 1
        values = []
        if word in {"HORIZONTAL", "VERTICAL"}:
            phrase(p, ("ONLY",), word)
            word += " ONLY"
        elif word in _AXES:
            values = bounds(p, _FIELDS, word)
            if not values:
                p._field_error(word + " requires a constraint")
        fields.append(p._finish_node(ast.GeometryOption(word, values), i))
    return ast.DRCOp(OP, [layer], [], fields, **loc)


def validate(v, n):
    seen = set()
    for f in n.modifiers:
        key = f.kind
        if key in seen or key.endswith(" ONLY") and seen & {"HORIZONTAL ONLY", "VERTICAL ONLY"}:
            v.error("semantic.array_region.option", "Repeated or conflicting array option", f)
        seen.add(key)
        if key in _AXES:
            for bound in f.arguments:
                value = constant_number(bound.value)
                if bound.op == "!=":
                    v.error("semantic.array_region.comparison", "Array constraints do not support !=", bound)
                if value is not None and (value < 0 or value == 0 and bound.op == "<"):
                    v.error("semantic.array_region.value", "Expected a nonnegative bound; < 0 is not permitted", bound.value)
            check_interval(v, f.arguments, "semantic.array_region.interval")
    for f in n.modifiers:
        if (f.kind == "STEPX" and "VERTICAL ONLY" in seen or f.kind == "STEPY" and "HORIZONTAL ONLY" in seen):
            v.error("semantic.array_region.axis", "Spacing constraint conflicts with the array direction", f)
