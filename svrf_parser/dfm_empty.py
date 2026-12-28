"""DFM EMPTY layer selector and optional uniqueness flag."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM EMPTY"
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def parse(p, loc, op_name):
    try:
        i = p._next_non_newline_index()
        fields.keep_infix_line(p, i, op_name, "selector 1, 2 or 3")
        p.pos = i
        t = p.tokens[i]
        if t.type != T.NUMBER or t.raw not in {"1", "2", "3"} or p._field_definition(i):
            p._field_error(op_name + " requires selector 1, 2 or 3", i)
        p.pos = i+1
        selector = p._finish_node(ast.NumberLiteral(int(t.raw)), i)

        modifiers = []
        while fields.head(p, i := p._next_non_newline_index(), {"UNIQUE"}):
            if fields.keep_infix_line(p, i, op_name):
                break
            if modifiers:
                p.pos = i
                p._field_error("Repeated DFM EMPTY UNIQUE", i)
            p.pos = i+1
            modifiers.append(p._finish_node(ast.GeometryOption("UNIQUE", []), i))
        if p.tokens[i].raw in _ARITHMETIC:
            p.pos = i
            p._field_error(op_name + " requires a literal selector", i)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [selector], [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
