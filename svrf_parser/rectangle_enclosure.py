"""Ordered four-side rules for RECTANGLE ENCLOSURE, distinct from ENCLOSE RECTANGLE."""

from . import ast
from .measurement_fields import (argument, bounds, check_interval, head, no_extra_field, phrase,
                                 resume_before_field)
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup

OP = "RECTANGLE ENCLOSURE"
_RULES = {"GOOD", "BAD"}
_OPTIONS = _RULES | {"ABUT", "SINGULAR", "OUTSIDE", "ORTHOGONAL"}
_METRICS = {"OPPOSITE", "SQUARE"}
_WORDS = _OPTIONS | _METRICS | {"EXTENDED", "ALSO", "STRADDLING", "ONLY"}


def _side(p, rule):
    start = p._next_non_newline_index()
    spacing = argument(p, _WORDS, rule, "four spacings", numeric=True, keep_next=True)
    metric = None
    if head(p, i := p._next_non_newline_index(), _METRICS):
        kind = p.tokens[i].value
        p.pos = i + 1
        args = []
        if kind == "OPPOSITE" and head(p, j := p._next_non_newline_index(), {"EXTENDED"}):
            p.pos = j + 1
            kind = "OPPOSITE EXTENDED"
            args.append(argument(p, _WORDS, kind, "a distance", numeric=True, keep_next=True))
        metric = p._finish_node(ast.GeometryOption(kind, args), i)
    return p._finish_node(ast.EnclosureSide(spacing, metric), start)


def parse(p, loc):
    layers, fields, seen = [], [], set()
    for remaining in (2, 1):
        resume_before_field(p, remaining, _OPTIONS)
        layers.append(argument(p, _OPTIONS, OP, "two polygon layers", layer=True, keep_next=True))
    while head(p, i := p._next_non_newline_index(), _OPTIONS):
        word = kind = p.tokens[i].value
        # After a complete rule, OUTSIDE without ALSO belongs to the outer expression.
        if word == "OUTSIDE" and not head(p, p._next_non_newline_index(i + 1), {"ALSO"}):
            break
        if word not in _RULES and word in seen:
            p._field_error("Repeated " + OP + " " + word, i)
        seen.add(word)
        p.pos = i + 1
        args = []
        if word in _RULES:
            args = [_side(p, word) for _ in range(4)]
        elif word == "ABUT":
            args = bounds(p, _WORDS, word, numeric=True, keep_next=True)
        elif word == "OUTSIDE":
            phrase(p, ("ALSO",), word)
            kind = "OUTSIDE ALSO"
            if head(p, j := p._next_non_newline_index(), {"STRADDLING"}):
                p.pos = j + 1
                kind += " STRADDLING"
        elif word == "ORTHOGONAL":
            phrase(p, ("ONLY",), word)
            kind = "ORTHOGONAL ONLY"
        fields.append(p._finish_node(ast.GeometryOption(kind, args), i))
    if not seen & _RULES:
        p._field_error(OP + " requires a GOOD or BAD rule")
    no_extra_field(p, OP)
    return ast.DRCOp(OP, layers, [], fields, **loc)


def fact_fields(op):
    yield from (("layer", x) for x in op.operands)
    yield from (("scalar", x) for x in op.modifiers)


def validate(v, op, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)

    def number(x):
        return constant_number(x, lookup=lookup, on_error=v.error)

    for layer in op.operands:
        if selection_layer_kind(v, scope, layer) in {"edge", "error"}:
            v.error("semantic.rectangle_enclosure.layer_kind", OP + " requires polygon layers", layer)
    for field in op.modifiers:
        if field.kind == "ABUT":
            for c in field.arguments:
                x = number(c.value)
                if x is not None and (x < 0 or x >= 180 or x == 0 and c.op == "<"):
                    v.error("semantic.rectangle_enclosure.angle", "ABUT angles must be in [0, 180)", c)
            check_interval(v, field.arguments, "semantic.rectangle_enclosure.interval", lookup)
        elif field.kind in _RULES:
            for side in field.arguments:
                value = number(side.spacing)
                if value is not None and (value < 0 or value == 0 and side.metric):
                    v.error("semantic.rectangle_enclosure.spacing",
                            "Spacing must be non-negative and positive with a metric", side.spacing)
                if side.metric and side.metric.arguments:
                    distance = side.metric.arguments[0]
                    x = number(distance)
                    if x is not None and x <= 0:
                        v.error("semantic.rectangle_enclosure.extension",
                                "OPPOSITE EXTENDED requires a positive distance", distance)
