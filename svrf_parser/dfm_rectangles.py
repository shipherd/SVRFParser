"""DFM rectangle generation, property-based stamping and short-edge removal."""

from . import ast, measurement_fields as fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import integral_operand
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

RECTANGLES = "DFM RECTANGLES"
STAMP = "DFM STAMP"
REMOVE = "DFM REMOVE EDGE"
OPS = {RECTANGLES, STAMP, REMOVE}

_COMMON = {"RESGRID", "NOWARN"}
_ARRAY = _COMMON | {"OFFSET", "MAINTAIN"}
_MAX = _COMMON | {"MINSIZE", "REPEAT", "FILTERX", "FILTERY"}
_RECT_FIELDS = _ARRAY | _MAX | {"MAX", "SPACING", "REGION", "NREPEATS", "ALL", "TAG"}
_NUMBER_FIELDS = _RECT_FIELDS - {"MAX"}
_REMOVE_FIELDS = {"NONOTCH", "NOHOLE"}
_BY = {"BY"}
_FIELDS = {RECTANGLES: _RECT_FIELDS, STAMP: _BY, REMOVE: _REMOVE_FIELDS}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _max_call(p, i):
    return fields.head(p, i, {"MAX"}) and p.tokens[i+1].raw == "("


def _scalar_stop(p, i):
    return (p.tokens[i].type == T.STRING or fields.head(p, i, _RECT_FIELDS) and not _max_call(p, i)
            or i > p.pos and p.tokens[i-1].type == T.NEWLINE and i != p._next_non_newline_index()
            and (p._segmenter.starts_infix_line(i) or p._field_starts_statement(i)))


def _grid_directive(p, i):
    # A keyword alone can still be a variable, including a wrapped name suffix.
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].type in NAME_PART_TYPES
            and p._starts_line_statement_at(i) and match_tokens(p.tokens, i) is not None
            and not fields.head(p, i+1, _RECT_FIELDS) and not fields.head(p, i+1, p._segmenter.config.infix_words))


def _grid_stop(p, i):
    if _scalar_stop(p, i):
        return True
    # A dangling qualifier must not turn the next directive into a grid variable.
    if p.tokens[i].type != T.IDENT:
        return False
    end = fields.atom_end(p, i)
    return (end is not None and end > i+1 and p.tokens[end-2].type == T.NEWLINE
            and _grid_directive(p, end-1))


def _bad_bracket(p, i):
    # Skip assignments inside a closed field before recovering the rest of its row.
    close = p._segmenter.closing_bracket(i)
    if close is not None and p.tokens[close].line == p.tokens[i].line:
        p.pos = close+1
        p._field_error("Unexpected bracket field in DFM RECTANGLES", i)
    p.pos = i
    fields.reject_bracket_field(p, RECTANGLES)


def _argument_start(p, keys, optional=False):
    i = p._next_non_newline_index()
    if keys is _RECT_FIELDS and not optional and p.tokens[i].raw == "[":
        _bad_bracket(p, i)
    # Bound recovery before an incomplete expression can consume a definition.
    if p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after DFM argument", i)
    if not optional and i != p.pos and fields.head(p, i, keys) and not p._segmenter.starts_infix_line(i):
        p.pos = i
    return i


def _invalid_field(p, i, message):
    if (p.tokens[i].type in {T.IDENT, T.NUMBER, T.STRING} and not p._field_definition(i)
            and not p._field_starts_statement(i) and not p._segmenter.starts_infix_line(i)):
        p.pos = i
    p._field_error(message, i)


def _layer(p, op):
    i = _argument_start(p, _FIELDS[op])
    if i != p.pos and not p._field_definition(i):
        # A wrapped STAMP input followed by BY resembles a separate infix line.
        if op == STAMP:
            end = fields.atom_end(p, i)
            if end is not None and fields.head(p, p._next_non_newline_index(end), _BY):
                p.pos = i
        # A directive prefix such as MASK alone can still be a layer name.
        elif (p.tokens[i].type == T.IDENT and p._field_starts_statement(i)
              and not p._segmenter.starts_operation_at(i) and not match_tokens(p.tokens, i)
              and not p._segmenter.starts_infix_line(i)):
            p.pos = i
    reserved = _NUMBER_FIELDS if op == RECTANGLES and _max_call(p, i) else _FIELDS[op]
    return fields.argument(p, reserved, op, "an input layer", layer=True, keep_next=True)


def _option(p, start, args=(), kind=None):
    return p._finish_node(ast.GeometryOption(kind or p.tokens[start].value, list(args)), start)


def _take(p, word):
    i = p._next_non_newline_index()
    if fields.head(p, i, {word}) and not fields.keep_infix_line(p, i, RECTANGLES):
        p.pos = i+1
        return True
    return False


def _label(p, owner):
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, owner, "a quoted property name")
    t = p.tokens[i]
    if owner == "TAG" and t.raw == "[":
        _bad_bracket(p, i)
    if t.type != T.STRING or not t.value or p._field_definition(i):
        _invalid_field(p, i, owner + " requires a nonempty quoted property name")
    p.pos = i+1
    return p._finish_node(ast.DfmPropertyLabel(t.value), i)


def _dimensions(p, owner, minimum, maximum, *, properties=False):
    keys = _REMOVE_FIELDS if owner == REMOVE else _RECT_FIELDS
    stop = _grid_stop if owner == "RESGRID" else _scalar_stop
    label = "a dimension or quoted property" if properties else "a numeric value"
    values = []
    for n in range(maximum):
        optional = n >= minimum
        i = _argument_start(p, keys, optional)
        # A missing second axis can otherwise consume a same-line directive.
        if owner == "RESGRID" and not optional and i == p.pos and _grid_directive(p, i):
            t = p.tokens[i]
            raise ParseError("RESGRID requires a numeric value", t.line, t.col, t, recovery_end=i, recovery_limit=i)
        if p.tokens[i].type == T.STRING and not p._field_definition(i):
            if optional and fields.keep_infix_line(p, i, owner):
                break
            if not properties:
                _invalid_field(p, i, owner + " requires a numeric value")
            value = _label(p, owner)
        else:
            reserved = _NUMBER_FIELDS if keys is _RECT_FIELDS and _max_call(p, i) else keys
            if (keys is _RECT_FIELDS and p._can_start_expression_token(p.tokens[i]) and p.tokens[i].raw != "["
                    and not fields.head(p, i, reserved) and not p._field_definition(i)
                    and not fields.keep_infix_line(p, i, owner, None if optional else label)
                    and fields.scalar_end(p, i, stop) is None):
                p.pos = i
                p._field_error(owner + " requires " + label, i)
            value = fields.argument(p, reserved, owner, label, numeric=True, optional=optional, keep_next=True)
        if value is None:
            break
        values.append(value)
    return values


def _repeat(p):
    args = _dimensions(p, "REPEAT", 1, 2)
    if _take(p, "NREPEATS"):
        i = p.pos-1
        if _take(p, "ALL"):
            count = [_option(p, p.pos-1)]
        else:
            count = _dimensions(p, "NREPEATS", 1, 1)
        args.append(_option(p, i, count))
    if _take(p, "TAG"):
        args.append(_option(p, p.pos-1, [_label(p, "TAG")]))
    return args


def _rectangles(p, operands):
    options = []
    if not _max_call(p, p._next_non_newline_index()) and _take(p, "MAX"):
        options.append(_option(p, p.pos-1))
        allowed = _MAX
    else:
        operands.extend(_dimensions(p, RECTANGLES, 3, 4, properties=True))
        allowed = _ARRAY

    seen = set()
    while fields.head(p, i := p._next_non_newline_index(), _RECT_FIELDS):
        if fields.keep_infix_line(p, i, RECTANGLES):
            break
        key = p.tokens[i].value
        p.pos = i+1
        slot = "FILTER" if key in {"FILTERX", "FILTERY"} else key
        if key not in allowed or slot in seen:
            p._field_error("Unexpected or repeated DFM RECTANGLES option " + key, i)
        seen.add(slot)
        args = []
        if key == "RESGRID":
            args = _dimensions(p, key, 0, 1)
            if args:
                args.extend(_dimensions(p, key, 1, 1))
        elif key == "OFFSET":
            args = _dimensions(p, key, 1, 2, properties=True)
        elif key == "MAINTAIN":
            fields.phrase(p, ("SPACING",), key)
            key = "MAINTAIN SPACING"
            if _take(p, "REGION"):
                key += " REGION"
        elif key == "MINSIZE":
            args = _dimensions(p, key, 2, 2)
        elif key == "REPEAT":
            args = _repeat(p)
        elif slot == "FILTER":
            args = _dimensions(p, key, 1, 1)
        options.append(_option(p, i, args, key))
    return options


def _stamp(p):
    i = p._next_non_newline_index()
    if not fields.head(p, i, _BY):
        _invalid_field(p, i, "DFM STAMP requires BY")
    p.pos = i+1
    by = _option(p, i, [_label(p, "BY")])
    if fields.head(p, j := p._next_non_newline_index(), _BY) and not fields.keep_infix_line(p, j, STAMP):
        _invalid_field(p, j, "Repeated DFM STAMP BY")
    return [by]


def _remove(p, operands):
    operands.extend(_dimensions(p, REMOVE, 1, 2))
    options, seen = [], set()
    while fields.head(p, i := p._next_non_newline_index(), _REMOVE_FIELDS):
        if fields.keep_infix_line(p, i, REMOVE):
            break
        key = p.tokens[i].value
        p.pos = i+1
        if key in seen:
            p._field_error("Repeated DFM REMOVE EDGE " + key, i)
        seen.add(key)
        options.append(_option(p, i))
    return options


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        operands = [_layer(p, op_name)]
        if op_name == STAMP:
            options = _stamp(p)
        elif op_name == RECTANGLES:
            options = _rectangles(p, operands)
        else:
            options = _remove(p, operands)
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if op_name == RECTANGLES and p.tokens[p.pos].raw in _ARITHMETIC:
            p._field_error("Unexpected operator after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            if op_name == RECTANGLES:
                _bad_bracket(p, p.pos)
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        if op_name == RECTANGLES and error.recovery_end is not None and error.recovery_limit is not None:
            i = p._next_non_newline_index(error.recovery_end)
            if i < error.recovery_limit and (p._segmenter.starts_infix_line(i) or p._field_starts_statement(i)):
                error.recovery_limit = i
        raise


def _numeric_fields(op):
    for value in op.operands[1:]:
        if not isinstance(value, ast.DfmPropertyLabel):
            yield "dimension", value
    for option in op.modifiers:
        for value in option.arguments:
            if isinstance(value, ast.GeometryOption):
                if value.kind == "NREPEATS" and not isinstance(value.arguments[0], ast.GeometryOption):
                    yield value.kind, value.arguments[0]
            elif not isinstance(value, ast.DfmPropertyLabel):
                yield option.kind, value


def fact_fields(op):
    yield "layer", op.operands[0]
    for _, value in _numeric_fields(op):
        yield "scalar", value


def validate(v, op, scope):
    layer = op.operands[0]
    kind = selection_layer_kind(v, scope, layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    if kind in {"edge", "error"}:
        v.error("semantic.dfm_rectangles.layer_kind", RECTANGLES + " requires a polygon layer", layer)
    elif kind == "original" and isinstance(layer, (ast.UnaryOp, ast.BinaryOp, ast.FuncCall)):
        constant_number(layer, lookup=lookup, on_error=v.error)
    for field, value in _numeric_fields(op):
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=field == "RESGRID")
        if x is None:
            continue
        if field == "dimension" and x <= 0:
            v.error("semantic.dfm_rectangles.dimension", "Rectangle dimensions and spacing must be positive", value)
        elif field == "RESGRID" and (x <= 0 or not x.is_integer() or not integral_operand(value, lookup)):
            v.error("semantic.dfm_rectangles.resgrid", "RESGRID requires positive integers", value)
        elif field in {"OFFSET", "MINSIZE"} and x < 0:
            v.error("semantic.dfm_rectangles." + field.lower(), field + " must be nonnegative", value)
