"""DFM layer translation by two independent distances or property names."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES
from .offgrid import layer_type
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM SHIFT"
_BY = {"BY"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")
_INFIX = PARSER_SPEC.table("infix_bp")
_LABELS = {None: "an input layer", "x": "an x offset or quoted property", "y": "a y offset or quoted property"}


def _reserved(p, i):
    if p.tokens[i].type == T.STRING or fields.head(p, i, _INFIX):
        return True
    return (p.tokens[i-1].type == T.NEWLINE and
            (p._segmenter.starts_infix_line(i) or
             p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)))


def _missing(p, i, label):
    if (i != p.pos and p.tokens[i].type in {T.IDENT, T.NUMBER, T.STRING} and
            not p._field_definition(i) and not p._field_starts_statement(i) and not p._segmenter.starts_infix_line(i)):
        p.pos = i
    p._field_error(OP + " requires " + label, i)


def _check_name(p, i, *, tail=False):
    if p.tokens[i].type not in NAME_PART_TYPES:
        return
    end = i+1
    while p.tokens[end].raw in {":", "::"}:
        part = p._next_non_newline_index(end+1)
        if p.tokens[part].type not in NAME_PART_TYPES or part != end+1 and (tail or p._field_definition(part)):
            p.pos = end
            p._field_error("Expected a name after qualifier in DFM SHIFT", end)
        if p.tokens[part].type == T.STRING and not p.tokens[part].value:
            p.pos = part
            p._field_error("Expected a nonempty name in DFM SHIFT", part)
        end = part+1
    if tail and end > i+1 and not p._field_definition(i) and not p._segmenter.starts_infix_line(i):
        p._field_error("Unexpected extra value after DFM SHIFT", i)


def _split_x(p, value, end):
    # Only split when there is no independent y. Walk the ungrouped additive
    # terms back to the separated sign, keeping the entire expression before it.
    j = p._next_non_newline_index(end)
    wrapped = p.tokens[j].raw in {"+", "-"}
    if not wrapped and not (p._field_definition(j) or p._field_starts_statement(j) or
                            fields.head(p, j, _INFIX) or j != end and p._segmenter.starts_infix_line(j)
                            or fields.atom_end(p, j) is None):
        return value
    k = p.pos
    node = value
    while isinstance(node, ast.BinaryOp) and node.op in {"+", "-"} and node.left.start_offset == node.start_offset:
        while k and p.tokens[k-1].end_offset > node.left.end_offset:
            k -= 1
        sign = p._next_non_newline_index(k)
        attached_plus = (node.op == "+" and node.left.end_offset < p.tokens[sign].offset
                         and p.tokens[sign].end_offset == p.tokens[sign+1].offset)
        if (sign == j if wrapped else attached_plus):
            p.pos = k
            return node.left
        node = node.left
    return value


def _argument(p, axis=None):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    _check_name(p, i)
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, OP)
    if t.raw == "(" and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after DFM SHIFT argument", i)
    if axis is None and i != p.pos and not p._field_definition(i):
        # A wrapped layer followed by BY resembles an independent infix line.
        end = fields.atom_end(p, i)
        if end is not None and fields.head(p, p._next_non_newline_index(end), _BY):
            p.pos = i
    label = _LABELS[axis]
    fields.keep_infix_line(p, i, OP, label)
    if fields.head(p, i, _BY):
        p.pos = i
        _missing(p, i, label)
    if axis is None:
        layer = fields.argument(p, _BY, OP, label, layer=True)
        if isinstance(layer, ast.StringLiteral) and not layer.value:
            p._field_error("Expected a nonempty DFM SHIFT layer name", i)
        return layer
    if t.type == T.STRING and not p._field_definition(i):
        p.pos = i+1
        if not t.value:
            p._field_error("Expected a nonempty DFM SHIFT property name", i)
        if p.tokens[p.pos].raw in {":", "::"}:
            p._field_error("Expected a single quoted DFM SHIFT property", p.pos)
        return p._finish_node(ast.DfmPropertyLabel(t.value), i)
    if t.raw.startswith("-"):
        p.pos = i
        p._field_error("Negative DFM SHIFT offsets require parentheses", i)
    end = fields.scalar_end(p, i, _reserved)
    if end is None:
        _missing(p, i, label)
    value = fields.argument(p, _BY, OP, label, numeric=True)
    return _split_x(p, value, end) if axis == "x" else value


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layer = _argument(p)
        i = p._next_non_newline_index()
        fields.keep_infix_line(p, i, OP, "BY")
        if not fields.head(p, i, _BY):
            _missing(p, i, "BY")
        p.pos = i+1
        args = [_argument(p, "x"), _argument(p, "y")]
        option = p._finish_node(ast.GeometryOption("BY", args), i)
        j = p._next_non_newline_index()
        if fields.head(p, j, _BY) and not fields.keep_infix_line(p, j, OP):
            p.pos = j
            p._field_error("Repeated DFM SHIFT BY", j)
        if p.tokens[p.pos].raw in _CMP or p.tokens[p.pos].raw in _ARITHMETIC:
            p._field_error("Unexpected operator after DFM SHIFT", p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, OP)
        _check_name(p, p.pos, tail=True)
        fields.no_extra_field(p, OP)
        return ast.DRCOp(op_name, [layer], [], [option], **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        if error.recovery_end is not None and error.recovery_limit is not None:
            i = p._next_non_newline_index(error.recovery_end)
            if i < error.recovery_limit and p._segmenter.starts_infix_line(i):
                error.recovery_limit = i
        raise


def fact_fields(op):
    yield "layer", op.operands[0]
    for value in op.modifiers[0].arguments:
        if not isinstance(value, ast.DfmPropertyLabel):
            yield "scalar", value


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, value in fact_fields(node):
        if role == "layer":
            kind = layer_type(v, scope, value)
            if kind == "invalid":
                v.error("semantic.dfm_shift.layer_kind", "Invalid original layer number", value)
                continue
            if kind != "original" or not isinstance(value, (ast.UnaryOp, ast.BinaryOp, ast.FuncCall)):
                continue
        constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
