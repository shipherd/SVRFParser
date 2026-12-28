"""Alignment, edge angles and center-of-gravity measurements."""

from . import ast
from .measurement_fields import argument as _argument, bounds as _bounds, head as _head, phrase as _phrase
from .scalar_values import constant_number
from .tokens import TokenType as T

_ANGLE = {"OBTUSE", "PATH_CENTERLINE", "TOLERANCE"}
_CONVEX = {"ANGLE1", "LENGTH1", "ANGLE2", "LENGTH2", "WITH", "ANGLE"}
_COG = {"RECTDEN", "ELLIPSEDEN", "EDGE", "INSIDE", "WINDOW", "STEP", "BACKUP", "CENTERS", "ERROR", "RDB"}
_DIRECTIONS = {"HORIZONTAL", "VERTICAL"}
_ALIGN_REQUIRED = ("INSIDE", "OUTSIDE", "EXTEND")
_ALIGN_BY = {*_ALIGN_REQUIRED, "OVERLAP"}
_ALIGN = _DIRECTIONS | _ALIGN_BY | {"MAXLENGTH", "MINLENGTH", "OFFSET_ONLY", "FILL_IN", "FILL_OUT", "FILL_EXT", "FILL_OVL"}


def _align_field_at(p, i):
    return _head(p, i, _ALIGN) and (p.tokens[i].value not in _ALIGN_BY
                                     or _head(p, p._next_non_newline_index(i+1), {"BY"}))


def align(p, loc):
    fault = None
    def reject(message, i):
        nonlocal fault
        if fault is None:
            fault = message, i

    layers, options = [], []
    for label in ("a primary layer", "a reference layer"):
        i = p._next_non_newline_index()
        if _head(p, i, _ALIGN):
            reject("DFM ALIGN requires " + label, i)
            break
        layers.append(_argument(p, _ALIGN, "DFM ALIGN", label, layer=True))
    i = p._next_non_newline_index()
    if _head(p, i, _DIRECTIONS):
        p.pos = i+1
        options.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    elif _head(p, i, _ALIGN):
        reject("DFM ALIGN requires HORIZONTAL or VERTICAL", i)
    elif (p.tokens[i].type in {T.IDENT, T.NUMBER, T.STRING} and not p._field_definition(i)
          and not p._field_starts_statement(i) and _align_field_at(p, p._next_non_newline_index(i+1))):
        reject("DFM ALIGN requires HORIZONTAL or VERTICAL", i)
        p.pos = i+1
    else:
        p._field_error("DFM ALIGN requires HORIZONTAL or VERTICAL", i)
    seen = set()
    # INSIDE and OUTSIDE without BY can start the next operation.
    while _align_field_at(p, i := p._next_non_newline_index()):
        key = p.tokens[i].value
        if key in _DIRECTIONS:
            reject("DFM ALIGN accepts one orientation", i)
            p.pos = i+1
            continue
        if key in seen:
            reject("Repeated DFM ALIGN option: " + key, i)
        seen.add(key)
        p.pos = i+1
        if key in _ALIGN_BY:
            _phrase(p, ("BY",), key)
            key += " BY"
        args = []
        if key != "OFFSET_ONLY":
            j = p._next_non_newline_index()
            if p.tokens[j].type == T.STRING and not p._field_definition(j):
                reject(key + " requires a distance", j)
                p.pos = j+1
            elif _head(p, j, _ALIGN):
                reject(key + " requires a distance", j)
            else:
                args.append(_argument(p, _ALIGN, key, "a distance", numeric=True))
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    # Keep known trailing fields in the same error, without claiming a new statement.
    if fault is not None:
        p._field_error(*fault)
    for key in _ALIGN_REQUIRED:
        if key not in seen:
            p._field_error("DFM ALIGN requires " + key + " BY")
    return ast.DRCOp("DFM ALIGN", layers, [], options, **loc)


def validate_align(v, n):
    options = [m for m in n.modifiers if isinstance(m, ast.GeometryOption)]
    if any(m.kind == "MAXLENGTH" for m in options):
        for m in options:
            if m.kind in {"OUTSIDE BY", "FILL_OUT"} and constant_number(m.arguments[0]) == 0:
                v.error("semantic.align.zero_distance", m.kind + " cannot be zero with MAXLENGTH", m.arguments[0])


def convex_edge(p, loc, left=None):
    layer = left if left is not None else _argument(p, _CONVEX, "CONVEX EDGE", "a layer", layer=True)
    endpoints = _bounds(p, _CONVEX, "CONVEX EDGE", numeric=True)
    options = []
    while _head(p, i := p._next_non_newline_index(), _CONVEX):
        key = p.tokens[i].value
        after = p._next_non_newline_index(i+1)
        if key == "WITH" and not _head(p, after, {"LENGTH"}):
            break
        if key == "ANGLE" and p.tokens[after].raw not in p._segmenter.config.comparison_symbols:
            break
        p.pos = i+1
        if key == "WITH":
            p.pos = after+1
            key = "WITH LENGTH"
        bounds = _bounds(p, _CONVEX, key, numeric=True)
        if not bounds:
            p._field_error(key + " requires a constraint")
        options.append(p._finish_node(ast.GeometryOption(key, bounds), i))
    return ast.DRCOp("CONVEX EDGE", [layer], endpoints, options, **loc)


def locate_measure(p, node, head, left=None):
    p._finish_node(node, head)
    if left is not None:
        node.set_span(left.line, left.col, node.end_line, node.end_col, left.start_offset, node.end_offset,
                      p._slice(left.start_offset, node.end_offset))
    return node


def angle(p, left=None):
    head = p.pos-1
    bounds = _bounds(p, _ANGLE, "ANGLE") if left is None else []
    layer = left if left is not None else _argument(p, _ANGLE, "ANGLE", "a layer", layer=True)
    expr = locate_measure(p, ast.UnaryOp("ANGLE", layer), head, left)
    if not bounds:
        bounds = _bounds(p, _ANGLE, "ANGLE")
    options = angle_options(p)
    return locate_measure(p, ast.ConstrainedExpr(expr, bounds, options), head, left) if bounds or options else expr


def constrained_angle(p, expr, loc):
    return ast.ConstrainedExpr(expr, _bounds(p, _ANGLE, "ANGLE"), angle_options(p), **loc)


def angle_options(p):
    options = []
    while _head(p, i := p._next_non_newline_index(), _ANGLE):
        key = p.tokens[i].value
        p.pos = i+1
        args = []
        if key == "PATH_CENTERLINE":
            _phrase(p, ("ONLY",), key)
            key += " ONLY"
        elif key == "TOLERANCE":
            args.append(_argument(p, _ANGLE, "ANGLE TOLERANCE", "a deviation"))
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    return options


def cog(p, loc):
    layer = _argument(p, _COG, "DFM COG", "a layer", layer=True)
    a = p._next_non_newline_index()
    mode = p.tokens[a].value if _head(p, a, {"RECTDEN", "ELLIPSEDEN"}) else None
    if mode:
        p.pos = a+1
    bounds = _bounds(p, _COG, "DFM COG")
    if not bounds:
        p._field_error("DFM COG requires a constraint")
    if mode:
        bounds = [p._finish_node(ast.GeometryOption(mode, bounds), a)]
    opts = []
    while _head(p, i := p._next_non_newline_index(), _COG):
        key = p.tokens[i].value
        if key in {"RECTDEN", "ELLIPSEDEN"}:
            p._field_error("DFM COG accepts one constraint mode", i)
        if key == "INSIDE" and not _head(p, p._next_non_newline_index(i+1), {"OF"}):
            break  # INSIDE can instead be the next infix operation.
        p.pos = i+1
        args = []
        if key in {"WINDOW", "STEP"}:
            args.append(_argument(p, _COG, "DFM COG " + key, "a dimension"))
            second = _argument(p, _COG, "", "", optional=True)
            if second is not None:
                args.append(second)
            opts.append(p._finish_node(ast.DensityDimensions(key, args), i))
            continue
        if key == "INSIDE":
            _phrase(p, ("OF",), key)
            key = "INSIDE OF"
            if p._take_field_token(T.IDENT, "EXTENT"):
                key += " EXTENT"
            elif p._take_field_token(T.IDENT, "LAYER"):
                key += " LAYER"
                args.append(_argument(p, _COG, key, "a layer", layer=True))
                j = p._next_non_newline_index()
                if p._take_field_token(T.IDENT, "BY"):
                    _phrase(p, ("POLYGON",), "BY")
                    args.append(p._finish_node(ast.OperationClause("BY POLYGON"), j))
            else:
                for _ in range(4):
                    j = p._next_non_newline_index()
                    if p.tokens[j].raw == "-":
                        p._field_error("Negative INSIDE OF coordinates require parentheses", j)
                    args.append(_argument(p, _COG, key, "four coordinates"))
        elif key == "CENTERS":
            if p._take_field_token(T.IDENT, "MAX"):
                key += " MAX"
            else:
                args.append(_argument(p, _COG, key, "a size or MAX"))
        elif key == "EDGE":
            _phrase(p, ("COUNT",), key)
            key += " COUNT"
            args.append(_argument(p, _COG, key, "an edge count"))
        elif key == "ERROR":
            _phrase(p, ("ONLY",), key)
            key += " ONLY"
        elif key == "RDB":
            j = p._next_non_newline_index()
            dest = None if _head(p, j, _COG) else p._literal_field(path=True)
            if dest is None:
                p._field_error("DFM COG RDB requires a filename", j)
            args.append(p._finish_node(ast.StringLiteral(str(dest)), j))
        opts.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp(op="DFM COG", operands=[layer], constraints=bounds, modifiers=opts, **loc)


def validate_convex(v, n):
    seen = {}
    for opt in n.modifiers:
        if not isinstance(opt, ast.GeometryOption):
            continue
        if opt.kind in seen:
            v.error("semantic.convex.duplicate", "Repeated CONVEX EDGE option", opt)
        seen.setdefault(opt.kind, opt)
        if opt.kind == "ANGLE":
            v.error("semantic.convex.angle", "Use ANGLE1 and ANGLE2 for endpoint angles", opt)
    detail = next((o for k, o in seen.items() if k in {"ANGLE1", "LENGTH1", "ANGLE2", "LENGTH2"}), None)
    if n.constraints and detail is not None:
        v.error("semantic.convex.form", "An endpoint count cannot be combined with detailed endpoint options", detail)
    elif not n.constraints and not {"ANGLE1", "ANGLE2"} <= seen.keys():
        v.error("semantic.convex.endpoints", "CONVEX EDGE requires an endpoint count or both ANGLE1 and ANGLE2",
                detail if detail is not None else n)


def validate_angle(v, n):
    obtuse = any(isinstance(m, ast.GeometryOption) and m.kind == "OBTUSE" for m in n.modifiers)
    if not n.constraints:
        v.error("semantic.angle.constraint", "ANGLE requires an angle constraint", n)
    for b in n.constraints:
        x = constant_number(b.value)
        if x is not None and (x < 0 or (x >= 180 if obtuse else x > 90 or x == 90 and b.op == ">")):
            v.error("semantic.angle.range", "Angle bound is outside the selected measurement range", b.value)
    _unique(v, n.modifiers, "angle")


def _unique(v, options, family):
    seen = set()
    for m in options:
        if isinstance(m, (ast.GeometryOption, ast.DensityDimensions)):
            key = m.kind.split()[0]
            if key in seen:
                v.error(f"semantic.{family}.duplicate", f"Repeated {key} option", m)
            seen.add(key)


def validate_cog(v, n):
    from .density import validate_cog_fields
    validate_cog_fields(v, n)
    _unique(v, n.modifiers, "cog")
    ellipse = any(isinstance(b, ast.GeometryOption) and b.kind == "ELLIPSEDEN" for b in n.constraints)
    grids = {m.kind: m.values for m in n.modifiers if isinstance(m, ast.DensityDimensions)}
    sizes = [constant_number(x) for x in grids.get("STEP", grids.get("WINDOW", []))]
    for m in n.modifiers:
        if not isinstance(m, ast.GeometryOption):
            continue
        if m.kind == "EDGE COUNT":
            x = constant_number(m.arguments[0])
            if not ellipse:
                v.error("semantic.cog.ellipse", "EDGE COUNT requires ELLIPSEDEN", m)
            if x is not None and (x <= 0 or x % 4 != 0):
                v.error("semantic.cog.edges", "EDGE COUNT must be a positive multiple of four", m.arguments[0])
        elif m.kind == "BACKUP" and "WINDOW" not in grids:
            v.error("semantic.cog.window", "BACKUP requires WINDOW", m)
        elif m.kind == "CENTERS":
            x = constant_number(m.arguments[0])
            if x is not None and (x <= 0 or any(s is not None and s > 0 and x >= s for s in sizes)):
                v.error("semantic.cog.center", "Center size must be positive and smaller than the grid", m.arguments[0])
