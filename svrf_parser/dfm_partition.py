"""Polygon partitioning with uniform or axis-specific separation."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .name_syntax import spelled_name
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM PARTITION"
_GAPS = {"GAP", "GAPX", "GAPY"}
_DIMENSIONS = _GAPS | {"JOG", "MINSIZE"}
_ORIENTATION = {"ORTHOGONAL", "ANGLED"}
_KEYS = _DIMENSIONS | _ORIENTATION | {"ONLY", "CENTERED", "GLOBALXY"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _scalar_stop(p, i):
    return fields.head(p, i, _KEYS) or (
        i > p.pos and p.tokens[i-1].type == T.NEWLINE and i != p._next_non_newline_index()
        and (p._segmenter.starts_infix_line(i) or p._field_starts_statement(i)))


def _invalid_argument(p, i, layer):
    if layer:
        if fields.head(p, i, _KEYS) or p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
            return i
        return None
    if p.tokens[i].type == T.STRING:
        return i
    # The expression parser also continues when the operator starts the next row.
    end = fields.scalar_end(p, i, _scalar_stop)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        i = p._next_non_newline_index(end)
        if _ARITHMETIC.get(p.tokens[i].raw, 0) <= 35:
            break
        end = fields.scalar_end(p, p._next_non_newline_index(i+1), _scalar_stop)
    return i if end is None else None


def _argument(p, owner, *, layer=False):
    label = "a polygon layer" if layer else "a numeric value"
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, owner, label)
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, owner)
    # Catch unfinished arithmetic before the expression parser reaches a definition.
    if not p._field_definition(i) and (bad := _invalid_argument(p, i, layer)) is not None:
        p.pos = bad
        p._field_error(f"{owner} requires {label}", bad)
    fields.resume_before_field(p, 1, _KEYS)
    value = fields.argument(p, _KEYS, owner, label, layer=layer, numeric=not layer)
    if layer and isinstance(value, ast.LayerRef) and any(p.tokens[j].type == T.STRING for j in range(i, p.pos)):
        value.name = spelled_name(p.tokens, i, p.pos, value.name)
    return value


def _take(p, choices, required=None):
    i = p._next_non_newline_index()
    if fields.head(p, i, choices) and not fields.keep_infix_line(p, i, OP, required):
        p.pos = i+1
        return i
    if required:
        fields.keep_infix_line(p, i, OP, required)
        if p.tokens[i].raw == "[":
            p.pos = i
            fields.reject_bracket_field(p, OP)
        if fields.head(p, i, _KEYS):
            p.pos = i
        p._field_error(OP + " requires " + required, i)
    return None


def _dimension(p, start):
    key = p.tokens[start].value
    value = _argument(p, key)
    return p._finish_node(ast.GeometryOption(key, [value]), start)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layer = _argument(p, op_name, layer=True)
        jog = _dimension(p, _take(p, {"JOG"}, "JOG"))
        gap = _dimension(p, _take(p, _GAPS, "GAP, GAPX or GAPY"))
        options = [jog, gap]
        if gap.kind == "GAPX" and (i := _take(p, {"GAPY"})) is not None:
            options.append(_dimension(p, i))
        options.append(_dimension(p, _take(p, {"MINSIZE"}, "MINSIZE")))
        for choices in (_ORIENTATION, {"CENTERED"}, {"GLOBALXY"}):
            i = _take(p, choices)
            if i is None:
                continue
            key = p.tokens[i].value
            if key in _ORIENTATION:
                _take(p, {"ONLY"}, "ONLY after " + key)
                key += " ONLY"
            options.append(p._finish_node(ast.GeometryOption(key, []), i))

        i = p._next_non_newline_index()
        if fields.head(p, i, _KEYS) and not fields.keep_infix_line(p, i, op_name):
            p.pos = i
            p._field_error("Repeated or misplaced " + op_name + " option", i)
        tail = p.tokens[i].raw
        if tail in _CMP or not options[-1].arguments and tail in _ARITHMETIC:
            p.pos = i
            p._field_error("Unexpected operator after " + op_name, i)
        if tail == "[":
            p.pos = i
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [layer], [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        end = error.recovery_end
        if end is not None and error.recovery_limit is not None and end < error.recovery_limit:
            following = p._next_non_newline_index(end)
            if p._segmenter.starts_infix_line(following):
                error.recovery_limit = following
        raise


def fact_fields(op):
    yield "layer", op.operands[0]
    for option in op.modifiers:
        for value in option.arguments:
            yield "scalar", value


def validate(v, node, scope):
    layer = node.operands[0]
    if selection_layer_kind(v, scope, layer) in {"edge", "error"}:
        v.error("semantic.dfm_partition.layer_kind", OP + " requires a polygon layer", layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for option in node.modifiers:
        if option.kind not in _DIMENSIONS:
            continue
        arg, = option.arguments
        value = constant_number(arg, lookup=lookup, on_error=v.error)
        if value is None:
            continue
        if option.kind in _GAPS:
            if value <= 0:
                v.error("semantic.dfm_partition.gap", option.kind + " must be positive", arg)
        elif value < 0:
            v.error("semantic.dfm_partition." + option.kind.lower(), option.kind + " must be nonnegative", arg)
