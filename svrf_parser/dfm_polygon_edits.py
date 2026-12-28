"""Polygon input and deviation fields for DFM DEANGLE and DFM MERGE."""

from . import ast, measurement_fields as fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

DEANGLE = "DFM DEANGLE"
MERGE = "DFM MERGE"
OPS = frozenset({DEANGLE, MERGE})
_MODES = {"INTERIOR", "EXTERIOR"}
_FIELDS = _MODES | {"BY"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _reserved(p, i):
    return fields.head(p, i, _FIELDS)


def _argument(p, op, *, layer):
    label = "a polygon layer" if layer else "a maximum deviation"
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, op, label)
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, op)
    keys = _FIELDS if op == DEANGLE else ()
    if not p._field_definition(i):
        # Bound incomplete expressions before they can absorb the next definition.
        if (fields.head(p, i, keys) or layer and t.raw == "(" and fields.atom_end(p, i) is None
                or not layer and p._segmenter.can_start_expression_token(t)
                and (t.type == T.STRING or fields.scalar_end(p, i, _reserved) is None)):
            p.pos = i
            p._field_error(f"{op} requires {label}", i)
        # A directive prefix alone (e.g. MASK) can name a wrapped layer.
        if (layer and i != p.pos and t.type == T.IDENT and p._field_starts_statement(i)
                and not p._segmenter.starts_operation_at(i) and not match_tokens(p.tokens, i)):
            p.pos = i
    return fields.argument(p, keys, op, label, layer=layer, numeric=not layer)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        operands = [_argument(p, op_name, layer=True)]
        options = []
        if op_name == DEANGLE:
            operands.append(_argument(p, op_name, layer=False))
        while _reserved(p, i := p._next_non_newline_index()):
            if fields.keep_infix_line(p, i, op_name):
                break
            key = p.tokens[i].value
            p.pos = i+1
            if op_name != DEANGLE or key not in _MODES or options:
                p._field_error("Unexpected or conflicting " + key + " in " + op_name, i)
            options.append(p._finish_node(ast.GeometryOption(key, []), i))
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise


def fact_fields(op):
    yield "layer", op.operands[0]
    if op.op == DEANGLE:
        yield "scalar", op.operands[1]


def validate(v, node, scope):
    layer = node.operands[0]
    if selection_layer_kind(v, scope, layer) in {"edge", "error"}:
        v.error("semantic.dfm_geometry.layer_kind", node.op + " requires a polygon layer", layer)
    if node.op == DEANGLE:
        deviation = node.operands[1]
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        value = constant_number(deviation, lookup=lookup, on_error=v.error)
        if value is not None and value <= 0:
            v.error("semantic.dfm_deangle.deviation", "Maximum deviation must be positive", deviation)
