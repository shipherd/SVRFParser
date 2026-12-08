"""Parse and validate rectangle selections and the distinct rectangle enclosure operations."""

from . import ast
from .measurement_fields import argument, bounds, head, phrase, window_coordinates
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OPS = {"RECTANGLE", "NOT RECTANGLE"}
ENCLOSE_OPS = {"ENCLOSE RECTANGLE", "NOT ENCLOSE RECTANGLE"}
_FIELDS = {"BY", "MEASURE", "ASPECT", "ORTHOGONAL", "FIXED", "CENTERLINE", "ABUT", "CORNER"}
_CMP = PARSER_SPEC.table("comparison_symbols")
FILL = "RECTANGLES"
_FILL_OPTIONS = {"OFFSET", "INSIDE", "MAINTAIN"}
_FILL_WORDS = _FILL_OPTIONS | {"OF", "LAYER", "SPACING"}


def fill(p, loc):
    def number(key, label, optional=False):
        return argument(p, _FILL_WORDS, key, label, numeric=True, optional=optional, keep_next=True)

    values = [number(FILL, label) for label in ("an x length", "a y length", "a spacing")]
    if (y := number(FILL, "a y spacing", True)) is not None:
        values.append(y)
    fields, seen = [], set()
    while head(p, i := p._next_non_newline_index(), _FILL_OPTIONS):
        key = p.tokens[i].value
        if key == "INSIDE" and not head(p, p._next_non_newline_index(i+1), {"OF"}):
            break  # An enclosing layer expression can have an infix INSIDE.
        word = key
        p.pos = i+1
        args = []
        if key == "OFFSET":
            args.append(number(key, "an offset"))
            if (y := number(key, "a y offset", True)) is not None:
                args.append(y)
        elif key == "INSIDE":
            phrase(p, ("OF",), key)
            if head(p, j := p._next_non_newline_index(), {"LAYER"}):
                p.pos = j+1
                key = "INSIDE OF LAYER"
                args.append(argument(p, _FILL_WORDS, key, "a polygon layer", layer=True, keep_next=True))
            else:
                key = "INSIDE OF"
                args = window_coordinates(p, _FILL_WORDS)
        else:
            phrase(p, ("SPACING",), key)
            key = "MAINTAIN SPACING"
        if word in seen:
            p._field_error("Repeated RECTANGLES "+word, i)
        seen.add(word)
        fields.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp(FILL, values, [], fields, **loc)


def fact_fields(op):
    yield from (("scalar", x) for x in op.operands)
    for f in op.modifiers:
        role = "layer" if f.kind == "INSIDE OF LAYER" else "scalar"
        yield from ((role, x) for x in f.arguments)


def validate_fill(v, op, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    def number(x):
        return constant_number(x, lookup=lookup, on_error=v.error)
    for x in op.operands:
        val = number(x)
        if val is not None and val <= 0:
            v.error("semantic.rectangles.dimension", "Rectangle lengths and spacing must be positive", x)
    for f in op.modifiers:
        if f.kind == "INSIDE OF LAYER":
            layer = f.arguments[0]
            if selection_layer_kind(v, scope, layer) in {"edge", "error"}:
                v.error("semantic.rectangles.layer_kind", "The fill restriction must be a polygon layer", layer)
        elif f.kind == "INSIDE OF":
            coords = list(map(number, f.arguments))
            for i in (0, 1):
                lo, hi = coords[i], coords[i+2]
                if lo is not None and hi is not None and hi <= lo:
                    v.error("semantic.rectangles.window", "The upper coordinate must exceed the lower coordinate", f.arguments[i+2])
        elif f.kind == "OFFSET":
            for x in f.arguments:
                val = number(x)
                if val is not None and val < 0:
                    v.error("semantic.rectangles.offset", "A rectangle offset cannot be negative", x)


def postfix(p, end):
    i = p._next_non_newline_index(end)
    t = p.tokens[i]
    if t.raw in {":", "::"} or t.type == T.IDENT and t.value == "ENCLOSURE":
        return False
    return (head(p, i, _FIELDS) or t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
            or t.type == T.SYMBOL and (t.raw in _CMP or t.raw in {")", "]", "}", ",", "?"})
            or t.type == T.IDENT and t.value in p._segmenter.config.infix_words
            or i != end and (p._field_definition(i) or p._field_starts_statement(i)))


def rectangle(p, op, loc, left=None):
    layers = [left] if left is not None else []
    if op in ENCLOSE_OPS:
        if not layers:
            layers.append(argument(p, _FIELDS, op, "an input layer", layer=True))
        for label in ("a width", "a length"):
            layers.append(argument(p, _FIELDS, op, label, numeric=True))
        mods = []
        while head(p, i := p._next_non_newline_index(), {"ORTHOGONAL", "FIXED"}):
            k = p.tokens[i].value
            p.pos = i+1
            if k == "ORTHOGONAL":
                phrase(p, ("ONLY",), k)
                k = "ORTHOGONAL ONLY"
            mods.append(p._finish_node(ast.GeometryOption(k, []), i))
        return ast.DRCOp(op, layers, [], mods, **loc)
    i = p._next_non_newline_index()
    if not layers and not (head(p, i, _FIELDS) or p.tokens[i].raw in _CMP):
        layers.append(argument(p, _FIELDS, op, "an input layer", layer=True))
    sides = bounds(p, _FIELDS, op, numeric=True)
    mods = []
    while head(p, i := p._next_non_newline_index(), _FIELDS):
        k = p.tokens[i].value
        j = p._next_non_newline_index(i+1)
        if k == "BY" and p.tokens[j].raw not in _CMP:
            break  # A scalar BY can belong to an enclosing operation.
        p.pos = i+1
        args = []
        if k in {"BY", "ASPECT", "ABUT"}:
            args = bounds(p, _FIELDS, k, numeric=True)
            if not args:
                p._field_error(k+" requires a constraint")
        elif k in {"MEASURE", "ORTHOGONAL"}:
            second = "EXTENTS" if k == "MEASURE" else "ONLY"
            phrase(p, (second,), k)
            k += " "+second
        elif k == "CORNER":
            args.append(argument(p, _FIELDS, k, "a length", numeric=True))
        elif k == "CENTERLINE":
            width = None if j != p.pos and p._segmenter.starts_infix_line(j) else argument(
                p, _FIELDS, k, "a width", optional=True, numeric=True)
            if width is not None:
                args.append(width)
        mods.append(p._finish_node(ast.GeometryOption(k, args), i))
    return ast.DRCOp(op, layers, sides, mods, **loc)


def reject_scalar_by(p):
    i = p.pos
    p.pos += 1
    argument(p, _FIELDS, "BY", "", optional=True, numeric=True)
    p._field_error("Rectangle BY requires a side constraint", i)


def _check_bounds(v, cs):
    limits = {}
    for c in cs:
        x = constant_number(c.value)
        if x is not None and (x < 0 or x == 0 and c.op == "<"):
            v.error("semantic.rectangle.bound", "A rectangle constraint cannot be negative or < 0", c)
        side = c.op[0]
        if limits and (side not in "<>" or side in limits or not set(limits) <= {"<", ">"}):
            v.error("semantic.rectangle.interval", "Expected one lower and one upper bound", c)
            break
        limits[side] = c.op, x
        if len(limits) == 2:
            lo, a = limits[">"]
            hi, b = limits["<"]
            if a is not None and b is not None and (a > b or a == b and (lo == ">" or hi == "<")):
                v.error("semantic.rectangle.interval", "Empty rectangle constraint interval", c)


def _trivial(cs):
    if len(cs) != 1 or cs[0].op not in {">", ">="}:
        return False
    x = constant_number(cs[0].value)
    return None if x is None else x == 0


def validate_rectangle(v, n):
    fields = {}
    first = n.constraints
    _check_bounds(v, first)
    for f in n.modifiers:
        if not isinstance(f, ast.GeometryOption):
            continue
        k = f.kind
        if k in fields:
            v.error("semantic.rectangle.duplicate", "Repeated rectangle option", f)
        fields[k] = f
        if k in {"ASPECT", "BY"}:
            _check_bounds(v, f.arguments)
        if k in {"CORNER", "CENTERLINE"} and f.arguments:
            x = constant_number(f.arguments[0])
            if x is not None and x <= 0:
                v.error("semantic.rectangle.length", k+" requires a positive length", f.arguments[0])
        if k == "ABUT":
            cs = f.arguments
            if len(cs) != 1 or cs[0].op != "==" or constant_number(cs[0].value) not in {None, 0, 90}:
                v.error("semantic.rectangle.abut", "ABUT requires == 0 or == 90", f)
    if n.op in ENCLOSE_OPS:
        for dim in n.operands[1:]:
            x = constant_number(dim)
            if x is not None and x <= 0:
                v.error("semantic.rectangle.dimension", "Enclosed rectangle dimensions must be positive", dim)
        if "FIXED" in fields and "ORTHOGONAL ONLY" not in fields:
            v.error("semantic.rectangle.fixed", "FIXED requires ORTHOGONAL ONLY", fields["FIXED"])
        return
    for k in ("BY", "MEASURE EXTENTS"):
        if k in fields and not first:
            v.error("semantic.rectangle.side", k+" requires a first side constraint", fields[k])
    if "MEASURE EXTENTS" in fields and "ORTHOGONAL ONLY" in fields:
        v.error("semantic.rectangle.extents", "MEASURE EXTENTS excludes ORTHOGONAL ONLY", fields["MEASURE EXTENTS"])
    fixed, center = fields.get("FIXED"), fields.get("CENTERLINE")
    if fixed and not (first and "BY" in fields and "ORTHOGONAL ONLY" in fields):
        v.error("semantic.rectangle.fixed", "FIXED requires ORTHOGONAL ONLY and both side constraints", fixed)
    for k in ("CENTERLINE", "ABUT", "CORNER"):
        if k in fields and (n.op == "NOT RECTANGLE" or not fixed):
            v.error("semantic.rectangle.output", k+" requires positive RECTANGLE with FIXED", fields[k])
    if center and ("ABUT" in fields or "CORNER" in fields):
        v.error("semantic.rectangle.centerline_conflict", "CENTERLINE excludes ABUT and CORNER", center)
    if center and fixed and first and "BY" in fields:
        a, b = _trivial(first), _trivial(fields["BY"].arguments)
        if a is not None and b is not None and a == b:
            v.error("semantic.rectangle.centerline_axis", "Exactly one side must have a trivial > 0 or >= 0 constraint", center)
