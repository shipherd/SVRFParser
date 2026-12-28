"""Edge segmentation by count or by alternating lengths."""

from . import ast, dimensional_operands, measurement_fields as fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

_KEYS = {"DISTRIBUTE"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _check_scalar(p, i, owner):
    t = p.tokens[i]
    if (not p._can_start_expression_token(t) or t.raw == "[" or p._field_definition(i)
            or fields.head(p, i, _KEYS) or p._field_starts_statement(i)):
        return

    def reserved(p, j):
        if j > i and p.tokens[j-1].type == T.NEWLINE:
            if p._segmenter.starts_infix_line(j):
                raise ParseError("Expected a numeric value in " + owner, t.line, t.col, t,
                                 recovery_end=j, recovery_limit=j)
            if p._field_starts_statement(j):
                return True
        return fields.head(p, j, _KEYS)

    # Arithmetic can wrap before or after its operator.
    end = fields.scalar_end(p, i, reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in _ARITHMETIC:
            break
        end = fields.scalar_end(p, p._next_non_newline_index(op+1), reserved)
    if end is None:
        p.pos = i
        p._field_error("Expected a numeric value in " + owner, i)


def _argument(p, owner, label, *, layer=False):
    i = p._next_non_newline_index()
    if fields.keep_infix_line(p, i, owner, label):
        return None
    grouped = p.tokens[i].raw == "("
    if grouped and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after DFM SEGMENT argument", i)
    if label and not layer and p.tokens[i].raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, owner)
    if label and i != p.pos:
        # A directive prefix alone can name a layer; never take a full head.
        prefix = (layer and p.tokens[i].type == T.IDENT and p._field_starts_statement(i)
                  and not p._segmenter.starts_operation_at(i) and not match_tokens(p.tokens, i))
        quoted = not layer and p.tokens[i].type == T.STRING
        if (prefix or quoted or fields.head(p, i, _KEYS)) and not p._field_definition(i):
            p.pos = i
    if not layer:
        _check_scalar(p, i, owner)
    value = fields.argument(p, _KEYS, owner, label, layer=layer, numeric=not layer, optional=label is None)
    if layer and grouped:
        # Parentheses select the alternate output, even around a single name.
        p._finish_node(value, i+1, p.pos-1)
        return p._finish_node(ast.ConstrainedExpr(value), i)
    if not layer and value is not None and not isinstance(value, ast.NumberLiteral) and any(
            isinstance(node, (ast.ConstrainedExpr, ast.StringLiteral)) or dimensional_operands.implicit_layer(node)
            for node in value.walk()):
        p._field_error("Expected a numeric value in " + owner, i)
    return value


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layer = _argument(p, op_name, "an edge layer", layer=True)
        operands = [layer, _argument(p, op_name, "a count or primary length")]
        gap = _argument(p, op_name, None)
        if gap is not None:
            operands.append(gap)

        modifiers = []
        while fields.head(p, i := p._next_non_newline_index(), _KEYS):
            if fields.keep_infix_line(p, i, op_name):
                break
            p.pos = i+1
            mode = _argument(p, "DISTRIBUTE", "a numeric mode")
            if gap is None:
                p._field_error("DISTRIBUTE requires two segment lengths", i)
            if modifiers:
                p._field_error("Repeated DFM SEGMENT DISTRIBUTE", i)
            modifiers.append(p._finish_node(ast.GeometryOption("DISTRIBUTE", [mode]), i))

        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
