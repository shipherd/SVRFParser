"""Circle generation and concentric-circle analysis."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

GENERATE = "DFM CIRCLE GENERATE"
ANALYZE = "DFM CIRCLE ANALYZE"
_OUTPUT = {"CENTER", "RING"}
_SHAPE = {"BY", "STADIUM", "OVAL"}
_ANALYZE = _OUTPUT | {"BY"}
_GENERATE = _SHAPE | {"UNMERGED", "ALIGNED"}
_HEADS = _OUTPUT | _GENERATE
_BY = {"VERTEX", "PROPERTY"}
_RESERVED = _HEADS | _BY
_CMP = PARSER_SPEC.table("comparison_symbols")


def _by_phrase(p, i):
    return fields.head(p, i, {"BY"}) and fields.head(p, i+1, _BY)


def _invalid(p, i, message):
    if p.tokens[i].raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, "A circle option")
    if not p._field_starts_statement(i) and not p._segmenter.starts_infix_line(i):
        p.pos = i
    p._field_error(message, i)


def _argument(p, op, *, layer):
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, op)
    if p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after circle argument", i)
    if i != p.pos and not p._field_definition(i):
        # A wrapped operand followed by BY looks like a new infix operation.
        end = fields.atom_end(p, i)
        if (end is not None and fields.head(p, end, {"BY"}) or _by_phrase(p, i)
                or not layer and p.tokens[i].type == T.STRING and not p._segmenter.starts_infix_line(i)
                or fields.head(p, i, _HEADS) and not p._segmenter.starts_infix_line(i)):
            p.pos = i
    return fields.argument(p, _RESERVED, op, "an input layer" if layer else "a vertex count",
                           layer=layer, numeric=not layer, keep_next=True)


def _property(p):
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, "BY PROPERTY", "a property name")
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.STRING} or not t.value or fields.head(p, i, _HEADS)
            or p._field_definition(i) or i != p.pos and p._field_starts_statement(i)):
        _invalid(p, i, "BY PROPERTY requires a property name")
    p.pos = i
    return p._finish_node(ast.DfmPropertyLabel(p._parse_name(preserve_case=True)), i)


def _options(p, op, generate):
    allowed = _GENERATE if generate else _ANALYZE
    options, seen = [], set()
    while fields.head(p, i := p._next_non_newline_index(), _HEADS):
        key = p.tokens[i].value
        if not fields.head(p, i+1, {"BY"}) and not _by_phrase(p, i) and fields.keep_infix_line(p, i, op):
            break
        p.pos = i+1
        slot = "OUTPUT" if key in _OUTPUT else "SHAPE" if key in _SHAPE else key
        if key not in allowed or slot in seen:
            p._field_error("Unexpected or conflicting " + key + " in " + op, i)
        seen.add(slot)
        args = []
        if key == "BY":
            j = p._next_non_newline_index()
            if not fields.head(p, j, _BY) or not generate and p.tokens[j].value != "VERTEX":
                _invalid(p, j, "Expected BY VERTEX or BY PROPERTY" if generate else "Expected BY VERTEX")
            p.pos = j+1
            key += " " + p.tokens[j].value
            if key == "BY PROPERTY":
                args.append(_property(p))
            else:
                seen.add("BY VERTEX")
        if "BY VERTEX" in seen and "ALIGNED" in seen:
            p._field_error("ALIGNED conflicts with BY VERTEX", i)
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    return options


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        generate = op_name == GENERATE
        fields.resume_before_field(p, 2 if generate else 1, _HEADS)
        operands = [_argument(p, op_name, layer=True)]
        if generate:
            operands.append(_argument(p, op_name, layer=False))
        options = _options(p, op_name, generate)
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
