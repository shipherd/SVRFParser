"""DFM TRANSFORM rotations, reflections and per-shape origins."""

from . import ast, dimensional_operands, measurement_fields as fields
from .exceptions import ParseError
from .name_syntax import in_layer_range
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM TRANSFORM"
_FIELDS = {"ROTATION", "CENTER", "FLIPX", "FLIPY", "INPLACE", "CLUSTER", "CENTROID"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _take(p, choices):
    i = p._next_non_newline_index()
    if fields.head(p, i, choices) and not fields.keep_infix_line(p, i, OP):
        p.pos = i+1
        return i
    return None


def _option(p, start, args):
    return p._finish_node(ast.GeometryOption(p.tokens[start].value, args), start)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or fields.head(p, i, _FIELDS)


def _valid_layer(value):
    if isinstance(value, ast.NumberLiteral):
        return isinstance(value.value, int) and value.value >= 0 and in_layer_range(str(value.value))
    if isinstance(value, ast.StringLiteral):
        return bool(value.value)
    if isinstance(value, (ast.UnaryOp, ast.BinaryOp, ast.ConstrainedExpr)):
        return dimensional_operands.implicit_layer(value)
    return True


def _argument(p, owner, *, layer=False, first_coord=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, owner)
    if t.raw == "(":
        end = fields.atom_end(p, i)
        if end is None:
            p.pos = i
            p._field_error("Expected ) after " + owner + " argument", i)
        # Keep a missing operand inside the transform's row recovery.
        last = end-2
        while p.tokens[last].type == T.NEWLINE:
            last -= 1
        if not layer and (last == i or p.tokens[last].raw in _ARITHMETIC):
            p.pos = end-1
            p._field_error("Expected a numeric value before )", p.pos)
    label = "a layer" if layer else "an angle or property" if owner == "ROTATION" else "a numeric value"
    fields.keep_infix_line(p, i, owner, label)
    if fields.head(p, i, _FIELDS):
        p.pos = i
        p._field_error(owner + " requires " + label, i)
    if layer:
        if t.raw in {"+", "-"}:
            p.pos = i
            p._field_error(owner + " requires " + label, i)
        value = fields.argument(p, _FIELDS, owner, label, layer=True)
        if not _valid_layer(value):
            p._field_error(owner + " requires " + label, i)
        return value
    if t.type == T.STRING and not p._field_definition(i):
        p.pos = i+1
        if owner != "ROTATION" or not t.value:
            p._field_error(owner + " requires " + label, i)
        return p._finish_node(ast.DfmPropertyLabel(t.value), i)
    end = fields.scalar_end(p, i, _reserved)
    if end is None:
        # A wrapped, unfinished sum belongs to this field, not a new statement.
        if not p._field_definition(i) and not p._field_starts_statement(i):
            p.pos = i
        p._field_error(owner + " requires " + label, i)
    bp = 35
    if first_coord:
        # Keep a sign for y if parsing x as a sum would leave no second coordinate.
        j = p._next_non_newline_index(end)
        if (_reserved(p, j) or p._field_definition(j) or p._field_starts_statement(j)
                or j != end and p._segmenter.starts_infix_line(j)
                or fields.atom_end(p, j) is None):
            bp = 36
    value = fields.argument(p, _FIELDS, owner, label, numeric=True, bp=bp)
    if not isinstance(value, ast.NumberLiteral) and any(
            isinstance(node, (ast.ConstrainedExpr, ast.StringLiteral)) or dimensional_operands.implicit_layer(node)
            for node in value.walk()):
        p._field_error(owner + " requires a numeric value", i)
    return value


def _options(p):
    options = []
    property_angle = False
    center = None
    if (start := _take(p, {"ROTATION"})) is not None:
        angle = _argument(p, "ROTATION")
        property_angle = isinstance(angle, ast.DfmPropertyLabel)
        args = [angle]
        center = _take(p, {"CENTER"})
        if center is not None:
            if property_angle:
                p._field_error("A rotation property cannot have CENTER", center)
            coords = [_argument(p, "CENTER", first_coord=True), _argument(p, "CENTER")]
            args.append(_option(p, center, coords))
        options.append(_option(p, start, args))
    for key in ("FLIPX", "FLIPY"):
        if (start := _take(p, {key})) is not None:
            options.append(_option(p, start, [_argument(p, key)]))
    if (start := _take(p, {"INPLACE"})) is not None:
        if center is not None:
            p._field_error("CENTER cannot be combined with INPLACE", start)
        args = []
        if (mode := _take(p, {"CLUSTER", "CENTROID"})) is not None:
            layers = [_argument(p, "CLUSTER", layer=True)] if p.tokens[mode].value == "CLUSTER" else []
            args.append(_option(p, mode, layers))
        options.append(_option(p, start, args))
    elif property_angle:
        p._field_error("A rotation property requires INPLACE")
    if (extra := _take(p, _FIELDS)) is not None:
        p._field_error("Unexpected or repeated DFM TRANSFORM option " + p.tokens[extra].value, extra)
    return options


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        fields.resume_before_field(p, 1, _FIELDS)
        layer = _argument(p, op_name, layer=True)
        options = _options(p)
        if p.tokens[p.pos].raw in _CMP:
            p._field_error("Unexpected constraint after " + op_name, p.pos)
        if p.tokens[p.pos].raw in _ARITHMETIC:
            p._field_error("Unexpected arithmetic after " + op_name, p.pos)
        if p.tokens[p.pos].raw == "[":
            fields.reject_bracket_field(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [layer], [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        # Include only subsequent option rows, never a definition or infix line.
        while error.recovery_end is not None and error.recovery_limit is not None:
            i = p._next_non_newline_index(error.recovery_end)
            if i >= error.recovery_limit or not fields.head(p, i, _FIELDS) or p._segmenter.starts_infix_line(i):
                break
            error.recovery_end = i+1
            fields.recover_field_row(p, error)
        raise
