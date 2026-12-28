"""Polygon inputs and mandatory measurement fields of DFM PITCH."""

from . import ast, dimensional_operands, measurement_fields as mf
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES, SpelledName
from .offgrid import layer_lookup
from .svrf_spec import PARSER_SPEC

OP = "DFM PITCH"
_MEASURES = ("MINWIDTH", "MINSPACE")
_AXES = {"HORIZONTAL", "VERTICAL"}
_FIELDS = set(_MEASURES) | _AXES
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _argument(p, owner, label, layers_left=0):
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        p.pos = i
        mf.reject_bracket_field(p, owner)
    # A dangling qualifier must not turn the next assignment into a longer name.
    j = i
    while p.tokens[j].type in NAME_PART_TYPES and p.tokens[j+1].raw in {":", "::"}:
        suffix = p._next_non_newline_index(j+2)
        if suffix != j+2 and p._field_definition(suffix):
            p.pos = j+1
            p._field_error("Incomplete qualified name", j+1)
        j = suffix
    if p.tokens[i].raw == "(" and mf.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after " + owner + " argument", i)
    mf.resume_before_field(p, layers_left or 1, _FIELDS)
    value = mf.argument(p, _FIELDS, owner, label, layer=bool(layers_left),
                        numeric=not layers_left, keep_next=True)
    # The general expression grammar can turn a bracketed property into a reference.
    if not layers_left and any(p.tokens[k].raw == "[" for k in range(i, p.pos)):
        p._field_error("Expected a numeric value in " + owner, i)
    for node in value.walk():
        if not layers_left and (isinstance(node, (ast.ConstrainedExpr, ast.StringLiteral))
                                or dimensional_operands.implicit_layer(node)):
            p._field_error("Expected a numeric value in " + owner, i)
        if isinstance(node, ast.LayerRef) and ":" in node.name and node.source_text:
            node.name = SpelledName(node.name, node.source_text)
    return value


def parse(p, loc):
    try:
        return _parse(p, loc)
    except ParseError as error:
        mf.recover_field_row(p, error)
        raise


def _parse(p, loc):
    layers = []
    for label in ("a design layer", "a region layer"):
        layers.append(_argument(p, OP, label, 2-len(layers)))
    fields, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        missing = next((key for key in (*_MEASURES, "direction") if key not in seen), None)
        label = "HORIZONTAL or VERTICAL" if missing == "direction" else missing
        # A required direction can finish the operation before an outer OR/AND.
        direction = "direction" not in seen and mf.head(p, i, _AXES)
        if not direction and mf.keep_infix_line(p, i, OP, label):
            break
        if p.tokens[i].raw == "[":
            p.pos = i
            mf.reject_bracket_field(p, OP)
        if not mf.head(p, i, _FIELDS):
            if missing:
                p._field_error(f"{OP} requires {label}", i)
            break
        key = p.tokens[i].value
        slot = key if key in _MEASURES else "direction"
        if slot in seen:
            p.pos = i
            p._field_error(f"{OP} repeats {slot}", i)
        p.pos = i + 1
        values = []
        if key in _MEASURES:
            values.append(_argument(p, key, "a numeric value"))
        fields.append(p._finish_node(ast.GeometryOption(key, values), i))
        seen.add(slot)
    tail = p.tokens[p.pos].raw
    if tail in _CMP or tail in _ARITHMETIC:
        p._field_error("Unexpected operator after " + OP, p.pos)
    mf.no_extra_field(p, OP)
    return ast.DRCOp(OP, layers, [], fields, **loc)


def validate(v, node, scope):
    kind = layer_lookup(v, scope)
    for layer in node.operands:
        if kind(layer) in {"edge", "error"}:
            v.error("semantic.dfm_pitch.layer_kind", "DFM PITCH requires a polygon layer", layer)
