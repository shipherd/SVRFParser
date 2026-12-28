"""DFM PATTERN CLUSTER and FILTER operation fields."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .tokens import TokenType as T


_FILTER = {"PROPERTY", "MIN", "MAX", "PRESERVE", "ALLOW_TIES"}
_LABELS = {"REF_CLASSIFY_PROPERTY", "CLUSTER_PROPERTY", "CLASS_COUNT", "PATTERN_COUNT", "REF_DUP_COUNT"}
_MODES = {"EDGE_TOLERANCE", "WINDOW_SIZE"}
_CLUSTER = _LABELS | _MODES | {
    "EXACT_CG", "LINE_ENDS", "WITH_LENGTH", "INSIDE_TOL", "OUTSIDE_TOL", "WINDOW_MARKER",
    "CROPPED", "IGNORE_EXTENT", "OUTPUT", "ALL", "REP", "NO_HIER", "STORE_PATTERNS",
}


def _peek(p, keys):
    i = p._next_non_newline_index()
    return (p.tokens[i].value if fields.head(p, i, keys) else None), i


def _require(p, owner, choices):
    key, i = _peek(p, choices)
    expected = " or ".join(choices)
    fields.keep_infix_line(p, i, owner, expected)
    if not key:
        p._field_error(owner + " requires " + expected, i)
    p.pos = i+1
    return i


def _option(p, i, args=()):
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, list(args)), i)


def _name(p, keys, owner):
    key, i = _peek(p, keys)
    t = p.tokens[i]
    marker = owner == "WINDOW_MARKER"
    what = "a marker name" if marker else "a property name"
    fields.keep_infix_line(p, i, owner, what)
    fields.resume_before_field(p, 1, keys)
    # Output properties are often named after their own keyword, e.g. CLASS_COUNT.
    if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
            or key and key != owner or i != p.pos and p._field_starts_statement(i)):
        p._field_error(owner + " requires " + what, i)
    p.pos = i
    name = p._parse_name(preserve_case=True)
    return p._finish_node(ast.StringLiteral(name) if marker else ast.DfmPropertyLabel(name), i)


def _layer(p, keys, owner, *, optional=False, inputs=()):
    key, i = _peek(p, keys)
    t = p.tokens[i]
    if not key and t.type == T.IDENT and not p._field_definition(i) and p._field_starts_statement(i):
        # MASK and similar command words can be inputs or name a PRESERVE source.
        if fields.keep_infix_line(p, i, owner, None if optional else "a layer"):
            return None
        j = p._next_non_newline_index(i+1)
        if keys is _FILTER and not optional and not fields.head(p, j, keys) and not p._field_definition(j):
            end = fields.atom_end(p, j)
            if end is not None:
                j = p._next_non_newline_index(end)
        if fields.head(p, j, keys) or any(isinstance(x, ast.LayerRef) and x.name == t.raw.upper() for x in inputs):
            p.pos = i+1
            return p._finish_node(ast.LayerRef(t.raw.upper()), i)
    return fields.argument(p, keys, owner, "a layer", layer=True, optional=optional, keep_next=True)


def _filter(p, op):
    layers = [_layer(p, _FILTER, op)]
    marker = _layer(p, _FILTER, op, optional=True)
    if marker is not None:
        layers.append(marker)
    start = _require(p, op, ("PROPERTY",))
    label = _name(p, _FILTER, "PROPERTY")
    mode = _require(p, "PROPERTY", ("MIN", "MAX"))
    options = [_option(p, start, [label, _option(p, mode)])]
    seen = set()
    while True:
        key, i = _peek(p, _FILTER)
        if not key or fields.keep_infix_line(p, i, op):
            break
        p.pos = i+1
        if key not in {"PRESERVE", "ALLOW_TIES"} or key in seen:
            p._field_error("Unexpected or repeated filter option " + key, i)
        seen.add(key)
        source = _layer(p, _FILTER, key, optional=True, inputs=layers) if key == "PRESERVE" else None
        options.append(_option(p, i, [] if source is None else [source]))
    return layers, options


def _number(p, key):
    return fields.argument(p, _CLUSTER, key, "a numeric value", numeric=True, keep_next=True)


def _edge_tolerance(p):
    mode = _require(p, "EDGE_TOLERANCE", ("EXACT_CG", "LINE_ENDS"))
    if p.tokens[mode].value == "EXACT_CG":
        return _option(p, mode, [_number(p, "EXACT_CG")])
    start = _require(p, "LINE_ENDS", ("WITH_LENGTH",))
    bounds = fields.bounds(p, _CLUSTER, "WITH_LENGTH", numeric=True, keep_next=True)
    if not 1 <= len(bounds) <= 2:
        p._field_error("WITH_LENGTH requires one or two bounds", start)
    args = [_option(p, start, bounds)]
    for key in ("INSIDE_TOL", "OUTSIDE_TOL"):
        i = _require(p, "LINE_ENDS", (key,))
        args.append(_option(p, i, [_number(p, key)]))
    return _option(p, mode, args)


def _cluster(p, op):
    layers = [_layer(p, _CLUSTER, op)]
    options, seen = [], set()
    cropped = representative = False
    while True:
        key, i = _peek(p, _CLUSTER)
        if not key or fields.keep_infix_line(p, i, op):
            break
        p.pos = i+1
        if key in seen or key in _MODES and seen & _MODES:
            p._field_error("Conflicting or repeated cluster option " + key, i)
        seen.add(key)
        args = []
        if key in _LABELS:
            args.append(_name(p, _CLUSTER, key))
        elif key == "EDGE_TOLERANCE":
            args.append(_edge_tolerance(p))
        elif key == "WINDOW_SIZE":
            args.append(_number(p, key))
            sub, j = _peek(p, {"WINDOW_MARKER", "CROPPED"})
            if sub and not fields.keep_infix_line(p, j, op):
                p.pos = j+1
                cropped = sub == "CROPPED"
                args.append(_option(p, j, [] if cropped else [_name(p, _CLUSTER, sub)]))
        elif key == "OUTPUT":
            j = _require(p, key, ("ALL", "REP"))
            representative = p.tokens[j].value == "REP"
            args.append(_option(p, j))
            sub, j = _peek(p, {"NO_HIER"})
            if representative and sub and not fields.keep_infix_line(p, j, op):
                p.pos = j+1
                args.append(_option(p, j))
        elif key not in {"IGNORE_EXTENT", "STORE_PATTERNS"}:
            p._field_error("Unexpected cluster option " + key, i)
        options.append(_option(p, i, args))

    # Global options may precede the tolerance mode, so check dependencies last.
    if "REF_CLASSIFY_PROPERTY" not in seen:
        p._field_error(op + " requires REF_CLASSIFY_PROPERTY", i)
    if not seen & _MODES:
        p._field_error(op + " requires EDGE_TOLERANCE or WINDOW_SIZE", i)
    if ("PATTERN_COUNT" in seen) != ("REF_DUP_COUNT" in seen):
        p._field_error("PATTERN_COUNT and REF_DUP_COUNT must be specified together", i)
    stored_rep = representative and "STORE_PATTERNS" in seen
    if cropped and not stored_rep:
        p._field_error("CROPPED requires STORE_PATTERNS and OUTPUT REP", i)
    if stored_rep and "IGNORE_EXTENT" in seen:
        p._field_error("IGNORE_EXTENT cannot be used with STORE_PATTERNS and OUTPUT REP", i)
    return layers, options


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layers, options = _filter(p, op_name) if op_name == "DFM PATTERN FILTER" else _cluster(p, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, layers, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
