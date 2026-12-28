"""Counted polygon records for DFM CREATE LAYER POLYGONS."""

from . import ast, dimensional_operands, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM CREATE LAYER POLYGONS"
_KEYS = {"NODAL", "ORDERED", "NET", "CELL"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _integer(p, *, count=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type != T.NUMBER or not isinstance(t.value, int)
            or t.value < (3 if count else 1) or p._field_definition(i)):
        p._field_error("Expected a vertex count of at least 3" if count else "NET requires a positive integer", i)
    p.pos = i+1
    return p._finish_node(ast.NumberLiteral(t.value), i)


def _cell(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.STRING} or not t.value or fields.head(p, i, _KEYS)
            or p._field_definition(i) or i != p.pos and p._field_starts_statement(i)):
        p._field_error("CELL requires a cell name", i)
    p.pos = i
    return p._finish_node(ast.StringLiteral(p._parse_name(preserve_case=True)), i)


def _polygon(p, nodal):
    start = p._next_non_newline_index()
    count = _integer(p, count=True)
    args = [count]
    for _ in range(2 * count.value):
        i = p._next_non_newline_index()
        if p.tokens[i].raw == "-":
            p._field_error("Parenthesize negative polygon coordinates", i)
        value = fields.argument(p, _KEYS, OP, "a coordinate", numeric=True, bp=50)
        if not isinstance(value, ast.NumberLiteral) and any(
                isinstance(node, ast.ConstrainedExpr) or dimensional_operands.implicit_layer(node)
                for node in value.walk()):
            p._field_error("Expected a numeric polygon coordinate", i)
        args.append(value)
    if p._take_field_token(T.IDENT, "NET"):
        i = p.pos-1
        if not nodal:
            p._field_error("NET requires NODAL", i)
        args.append(p._finish_node(ast.GeometryOption("NET", [_integer(p)]), i))
    elif nodal:
        p._field_error("NODAL requires NET on each polygon")
    if p._take_field_token(T.IDENT, "CELL"):
        i = p.pos-1
        args.append(p._finish_node(ast.GeometryOption("CELL", [_cell(p)]), i))
    # An unnamed numeric row keeps the coordinates grouped when printed.
    return p._finish_node(ast.TransitionClause(None, args), start)


def _list_end(p, start):
    # A malformed row still owns the rest of its list. Without a closing
    # bracket, stop before the next statement, not at the end of the deck.
    close = p._segmenter.closing_bracket(start)
    i = start+1
    while i != close:
        t = p.tokens[i]
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
            return i
        if close is None:
            if p._field_definition(i):
                return i
            if p.tokens[i-1].type == T.NEWLINE:
                # NET can look like a separate operation or an infix after the last y.
                j = i+1 if t.type == T.NUMBER else i
                net = fields.head(p, j, {"NET"}) and p.tokens[p._next_non_newline_index(j+1)].type == T.NUMBER
                if not net and (p._field_starts_statement(i) or p._segmenter.starts_infix_line(i)):
                    return i
        i += 1
    return i+1


def _list(p, nodal):
    start = p.pos-1
    rows = []
    try:
        while True:
            rows.append(_polygon(p, nodal))
            if p._take_field_token(T.SYMBOL, "]"):
                return p._finish_node(ast.BracketExpr(rows), start)
    except ParseError as error:
        end = _list_end(p, start)
        p.pos = min(p.pos, end)
        error.recovery_end = error.recovery_limit = end
        raise


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        modifiers = []
        for flag in ("NODAL", "ORDERED"):
            fields.keep_infix_line(p, p._next_non_newline_index(), op_name, "[")
            if p._take_field_token(T.IDENT, flag):
                modifiers.append(p._finish_node(ast.GeometryOption(flag, []), p.pos-1))
        fields.keep_infix_line(p, p._next_non_newline_index(), op_name, "[")
        if not p._take_field_token(T.SYMBOL, "["):
            p._field_error(op_name + " requires [")
        nodal = bool(modifiers) and modifiers[0].kind == "NODAL"
        modifiers.append(_list(p, nodal))
        tail = p.tokens[p.pos].raw
        if tail in _CMP or tail in _ARITHMETIC:
            p._field_error("Unexpected numeric operator after " + op_name, p.pos)
        if tail == "[":
            fields.reject_bracket_field(p, "A completed polygon list")
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [], [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
