"""DFM DENSITY input layers, window grid and gradient properties."""

from . import ast, measurement_fields as fields, measurement_formula
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OP = "DFM DENSITY"
_HEADS = {"INSIDE", "WINDOW", "BACKUP", "CENTERS", "GRADIENT"}
_FIELDS = _HEADS | {"CENTERED", "BY", "STEP", "MAX", "ONLY", "HALODEN", "SAME"}
_COMPARISONS = PARSER_SPEC.table("comparison_symbols")


def _keep_next(p, pos):
    # A wrapped operand before INSIDE OF or BY POLYGON is not an infix line.
    i = p._next_non_newline_index(pos)
    if i != pos:
        end = fields.atom_end(p, i)
        if end is not None and fields.head(p, end, {"INSIDE", "BY"}):
            tail = "OF" if p.tokens[end].value == "INSIDE" else "POLYGON"
            return not fields.head(p, p._next_non_newline_index(end + 1), {tail})
    return True


def _take(p, word):
    i = p._next_non_newline_index()
    if fields.head(p, i, {word}) and not (_keep_next(p, p.pos) and fields.keep_infix_line(p, i, OP)):
        p.pos = i + 1
        return True
    return False


def _option(p, start, kind, *args):
    return p._finish_node(ast.GeometryOption(kind, list(args)), start)


def _layer(p, owner, optional=False):
    return fields.argument(p, _FIELDS, owner, "a layer", layer=True,
                           optional=optional, keep_next=_keep_next(p, p.pos))


def _number(p, owner, optional=False):
    return fields.argument(p, _FIELDS, owner, "a numeric value", numeric=True,
                           optional=optional, keep_next=_keep_next(p, p.pos))


def _bounds(p, i):
    result = []
    while p.tokens[i].raw in _COMPARISONS:
        if result and (len(result) > 1 or {result[0].op[0], p.tokens[i].raw[0]} != {"<", ">"}):
            p._field_error("Expected one lower and one upper bound", i)
        result.append(fields.bound(p, i, _FIELDS, OP, numeric=True, keep_next=_keep_next(p, i + 1)))
        i = p._next_non_newline_index()
    return result


def _formula(p, start):
    # An unclosed bracket otherwise lets formula recovery skip a layer operation.
    i = start + 1
    while i < p.length:
        t = p.tokens[i]
        if t.raw in {"]", "{", "}"} or t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}:
            break
        if t.type == T.NEWLINE:
            i = p._next_non_newline_index(i)
            if p._field_definition(i):
                break
            fields.keep_infix_line(p, i, OP, "a complete formula")
        else:
            i += 1
    return measurement_formula.brackets(p, start)


def _grid(p, start, kind):
    dimensions = [_number(p, kind)]
    other = _number(p, kind, optional=True)
    if other is not None:
        dimensions.append(other)
    return p._finish_node(ast.DensityDimensions(kind, dimensions), start)


def _inside(p, start, options):
    fields.phrase(p, ("OF",), "INSIDE")
    if _take(p, "EXTENT"):
        options.append(_option(p, start, "INSIDE OF EXTENT"))
    elif _take(p, "LAYER"):
        kind = "INSIDE OF LAYER"
        options.append(_option(p, start, kind, _layer(p, kind)))
        if _take(p, "CENTERED"):
            i = p.pos - 1
            options.append(_option(p, i, "CENTERED", _number(p, "CENTERED")))
        elif _take(p, "BY"):
            i = p.pos - 1
            fields.phrase(p, ("POLYGON",), "BY")
            options.append(_option(p, i, "BY POLYGON"))
            return "BY POLYGON"
        return kind
    else:
        options.append(_option(p, start, "INSIDE OF", *fields.window_coordinates(p, _FIELDS)))
    return None


def _gradient(p, start, options):
    options.append(_option(p, start, "GRADIENT"))
    if _take(p, "MAX"):
        i = p.pos - 1
        fields.phrase(p, ("ONLY",), "MAX")
        options.append(_option(p, i, "MAX ONLY"))
    if _take(p, "HALODEN"):
        i = p.pos - 1
        if _take(p, "SAME"):
            options.append(_option(p, i, "HALODEN SAME"))
        else:
            options.append(_option(p, i, "HALODEN", _number(p, "HALODEN")))


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        return _parse(p, loc, op_name)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise


def _parse(p, loc, op_name):
    layers = [_layer(p, op_name)]
    while (layer := _layer(p, op_name, optional=True)) is not None:
        layers.append(layer)

    bounds, options, seen = [], [], set()
    region, centers_max = None, False
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.raw == "[":
            if "[" in seen:
                p._field_error("Repeated DFM DENSITY formula", i)
            seen.add("[")
            options.append(_formula(p, i))
            continue
        if t.raw in _COMPARISONS:
            if bounds or "GRADIENT" in seen:
                p._field_error("Unexpected DFM DENSITY constraint", i)
            bounds = _bounds(p, i)
            continue
        if i == p.pos and fields.head(p, i, {"RDB", "PRINT"}):
            p._field_error("Report options are not available for DFM DENSITY", i)
        if not fields.head(p, i, _FIELDS) or (_keep_next(p, p.pos) and fields.keep_infix_line(p, i, op_name)):
            break
        key = t.value
        # INSIDE without OF is an infix operation on the result.
        if key == "INSIDE" and not fields.head(p, p._next_non_newline_index(i + 1), {"OF"}):
            break
        p.pos = i + 1
        if key not in _HEADS or key in seen:
            p._field_error("Unexpected or repeated DFM DENSITY option " + key, i)
        seen.add(key)
        if key == "INSIDE":
            region = _inside(p, i, options)
        elif key == "WINDOW":
            options.append(_grid(p, i, key))
            if _take(p, "STEP"):
                options.append(_grid(p, p.pos - 1, "STEP"))
        elif key == "CENTERS":
            centers_max = _take(p, "MAX")
            if centers_max:
                options.append(_option(p, i, "CENTERS MAX"))
            else:
                options.append(_option(p, i, key, _number(p, key)))
        elif key == "GRADIENT":
            if bounds:
                p._field_error("GRADIENT excludes a constraint", i)
            _gradient(p, i, options)
        else:
            options.append(_option(p, i, key))
        if (region and centers_max) or (region == "BY POLYGON" and "GRADIENT" in seen):
            p._field_error("Incompatible DFM DENSITY options", i)

    if not bounds and "GRADIENT" not in seen:
        p._field_error("DFM DENSITY requires a constraint or GRADIENT", i)
    fields.no_extra_field(p, op_name)
    return ast.DRCOp(op_name, layers, bounds, options, **loc)
