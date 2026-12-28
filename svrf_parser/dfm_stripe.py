"""DFM STRIPE dimensions, orientation and distribution options."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM STRIPE"
_AXES = {"HORIZONTAL", "VERTICAL"}
_FIELDS = _AXES | {"DISTRIBUTE", "IGNORE_RESOLUTION"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _reserved(p, i):
    return fields.head(p, i, _FIELDS)


def _argument(p, owner, label, *, layer=False):
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, owner, label)
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, owner)
    # Bound an incomplete expression before it can absorb the next definition.
    if not p._field_definition(i) and (
            _reserved(p, i) or layer and t.raw == "(" and fields.atom_end(p, i) is None
            or not layer and (t.type == T.STRING or fields.scalar_end(p, i, _reserved) is None)):
        p.pos = i
        p._field_error(f"{owner} requires {label}", i)
    return fields.argument(p, _FIELDS, owner, label, layer=layer, numeric=not layer)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        fields.resume_before_field(p, 3, _AXES)
        operands = [_argument(p, op_name, "a polygon layer", layer=True)]
        for count, label in ((2, "a width"), (1, "a separation")):
            fields.resume_before_field(p, count, _AXES)
            operands.append(_argument(p, op_name, label))

        i = p._next_non_newline_index()
        if not fields.head(p, i, _AXES):
            fields.keep_infix_line(p, i, op_name, "HORIZONTAL or VERTICAL")
            if _reserved(p, i):
                p.pos = i
            p._field_error(op_name + " requires HORIZONTAL or VERTICAL", i)
        p.pos = i+1
        options = [p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)]
        while _reserved(p, i := p._next_non_newline_index()):
            if fields.keep_infix_line(p, i, op_name):
                break
            key = p.tokens[i].value
            if key in _AXES or key == options[-1].kind or options[-1].kind == "IGNORE_RESOLUTION":
                p.pos = i
                p._field_error("Repeated or misplaced " + op_name + " option", i)
            p.pos = i+1
            args = [_argument(p, key, "a mode")] if key == "DISTRIBUTE" else []
            options.append(p._finish_node(ast.GeometryOption(key, args), i))
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
