"""Layer and output options for DFM stadium and teardrop analysis."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

_OPTIONS = {"CENTER", "RING", "BY"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _option_start(p, op_name):
    i = p._next_non_newline_index()
    if not fields.head(p, i, _OPTIONS):
        return None
    # BY and VERTEX can both look like operators on a new infix line.
    tail = "VERTEX" if p.tokens[i].value == "BY" else "BY"
    if not fields.head(p, i+1, {tail}) and fields.keep_infix_line(p, i, op_name):
        return None
    return i


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        fields.resume_before_field(p, 1, _OPTIONS)
        i = p._next_non_newline_index()
        end = fields.atom_end(p, i)
        if p.tokens[i].raw == "(" and end is None:
            p.pos = i
            p._field_error("Expected ) after input layer", i)
        bad = None
        if _option_start(p, op_name) is not None:
            bad = (op_name + " requires an input layer", i)
        else:
            layer = fields.argument(p, _OPTIONS, op_name, "an input layer", layer=True,
                                    keep_next=end is None or not fields.head(p, end, {"BY"}))

        # Finish wrapped option phrases before reporting the first invalid one.
        modifiers = []
        while (i := _option_start(p, op_name)) is not None:
            key = p.tokens[i].value
            p.pos = i+1
            if key == "BY":
                j = p._next_non_newline_index()
                if not fields.head(p, j, {"VERTEX"}):
                    if (p.tokens[j].type in {T.IDENT, T.NUMBER, T.STRING} and not p._field_starts_statement(j)
                            and not fields.keep_infix_line(p, j, op_name)):
                        p.pos = j
                    bad = bad or ("BY requires VERTEX", j)
                    continue
                p.pos = j+1
                key = "BY VERTEX"
            if modifiers and (key != "BY VERTEX" or modifiers[-1].kind == key):
                bad = bad or ("Unexpected or repeated option in " + op_name, i)
            if not bad:
                modifiers.append(p._finish_node(ast.GeometryOption(key, []), i))

        if bad:
            p._field_error(*bad)
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [layer], [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
