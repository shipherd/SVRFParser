"""DFM JOGCLEAN axis thresholds and optional adjacency check."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM JOGCLEAN"
_FIELDS = ("JOGX", "JOGY", "ADJACENT")
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _argument(p, owner, *, layer=False):
    label = "a polygon layer" if layer else "a numeric value"
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, owner, label)
    if p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after " + owner + " argument", i)
    # A misplaced field or quoted threshold on a wrapped line belongs to this error.
    if fields.head(p, i, _FIELDS) or not layer and p.tokens[i].type == T.STRING and not p._field_definition(i):
        p.pos = i
    fields.resume_before_field(p, 1, _FIELDS)
    return fields.argument(p, _FIELDS, owner, label, layer=layer, numeric=not layer)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layer = _argument(p, op_name, layer=True)
        modifiers = []
        while True:
            i = p._next_non_newline_index()
            slot = len(modifiers)
            required = _FIELDS[slot] if slot < 2 else None
            if fields.keep_infix_line(p, i, op_name, required):
                break
            if not fields.head(p, i, _FIELDS):
                if required:
                    p._field_error(f"{op_name} requires {required}", i)
                break
            key = p.tokens[i].value
            if slot == len(_FIELDS) or key != _FIELDS[slot]:
                p.pos = i
                p._field_error(f"Unexpected or repeated {key} in {op_name}", i)
            p.pos = i+1
            args = [_argument(p, key)] if required else []
            modifiers.append(p._finish_node(ast.GeometryOption(key, args), i))
        tail = p.tokens[p.pos].raw
        if tail in _CMP or len(modifiers) == 3 and tail in _ARITHMETIC:
            p._field_error("Unexpected operator after " + op_name, p.pos)
        if tail == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [layer], [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
