"""Named input, capture and classification clauses for DFM PATTERN."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .tokens import TokenType as T


_POLYGON = {"LAYER_TARGET", "CLASSIFY_PROPERTY", "DUP_COUNT", "OUTPUT", "OUTPUT_LAYER",
            "ADD_PROPERTY", "MATCH_ORIENTATIONS", "CAPTURE_ORIENT"}
_COMMON = {"LAYER_TARGET", "MAX_LENGTH", "OUTPUT_LAYER", "OUTFILE", "PATTERN_ATTR",
           "STORE_PATTERNS", "LAYER_PATTERN_MARKER", "SELECT_BY_PROP", "PATTERN_NAME_PREFIX",
           "DUP_COUNT", "MATCH_ORIENTATIONS", "CAPTURE_ORIENT"}
_CAPTURE = _COMMON | {
    "LAYER_HOTSPOT", "PATTERN_HALO", "MAX_SEARCH", "LAYER_PATTERN_MASK", "LAYER_EMPTY",
    "LAYER_REGION", "MERGE_MARKERS", "EXTENT_TRACING", "PATTERN_NAME_PROP", "PATTERN_CGLOBAL",
    "LAYER_CGLOBAL", "MATCH_ORIENT", "MATCH_ROTATION", "MATCH_TYPE", "PATTERN_ORIENT",
    "PATTERN_PROP", "OUTPUT_PROP", "INDEX_PROP", "PATTERN_KEY", "COMMENT",
}
_CLASSIFY = _COMMON | _POLYGON | {
    "SEED", "HALO", "ALLOWED_SHIFT", "CLASSIFY_SEED", "LAYER_MASK", "PATTERN_NAME",
    "ADD_ATTRIBUTE", "PATTERN_SYMMETRY", "REFERENCE_LIB",
}
_REPEAT = {"LAYER_TARGET", "LAYER_EMPTY", "LAYER_REGION", "LAYER_CGLOBAL", "LAYER_PATTERN_MARKER",
           "PATTERN_ATTR", "PATTERN_PROP", "PATTERN_KEY", "ADD_PROPERTY"}
_LABELS = {"PATTERN_NAME_PROP", "CAPTURE_ORIENT", "INDEX_PROP", "DUP_COUNT", "CLASSIFY_PROPERTY",
           "SELECT_BY_PROP", "PATTERN_PROP"}
_SOURCES = {"LAYER_HOTSPOT", "LAYER_PATTERN_MASK", "SEED", "LAYER_MASK"}
_ORIGINS = {"FROM_EXTENTS", "FROM_EDGES"}
_AGGREGATES = {"MIN", "MAX", "AVG"}
_REFERENCE = {"OUTREF_ALL", "NEW_PAT_PROP", "OUTFILE_NEW", "OUTFILE_COMMON"}
_MARKERS = {"BBOX", "BBOX10", "HOTSPOT", "MASK", "DRAWN_LAYER", "MATCHED_LAYER"}
_CHOICES = {
    "OUTPUT_LAYER": {"AUTO", "BBOX", "BBOX10"},
    "MATCH_ORIENTATIONS": {"YES", "NO", "X_AXIS", "Y_AXIS", "ROTATION", "REFLECTION"},
    "PATTERN_NAME": {"COUNTER", "CLASSIFY_PROPERTY"},
    "ADD_ATTRIBUTE": {"PATTERN_LOCATION"},
}
_FIELDS = _CAPTURE | _CLASSIFY | _ORIGINS | _AGGREGATES | _REFERENCE | {
    "BY_POLYGON", "LAYER_NUMBER", "DONT_CARE", "DENSITY_PROP", "VERTEX_PROP", "PROP_NAME",
    "KEEP_ORIGINAL_DENSITY", "KEEP_ORIGINAL_VERTEX", "SEARCH_LEVEL", "EXACT", "ONLY", "APPEND",
    "OVERWRITE", "KEEP_ORIGINAL", "NUM_START", "CLASS_SORT_KEY", "ASCENDING", "DESCENDING",
    "CONSISTENT", "NO_HIER", "UNIQUE", "ALL", "NUM", "STRING", "FLOAT", "INTEGER",
    "DIM_MIN_WIDTH", "DIM_MIN_SPACE", "DIM_MIN_C2C",
}


def _peek(p, keys=_FIELDS):
    i = p._next_non_newline_index()
    return (p.tokens[i].value if fields.head(p, i, keys) else None), i


def _option(p, i, args=()):
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, list(args)), i)


def _take(p, key):
    word, i = _peek(p, {key})
    if not word or fields.keep_infix_line(p, i, key):
        return False
    p.pos = i+1
    return True


def _missing(p, owner, what, i):
    fields.keep_infix_line(p, i, owner, what)
    # A wrapped bad option belongs to this clause, but not a fresh statement.
    if (i != p.pos and p.tokens[i].type in {T.IDENT, T.NUMBER, T.STRING}
            and not p._field_definition(i) and (fields.head(p, i, _FIELDS) or not p._field_starts_statement(i))):
        p.pos = i+1
    p._field_error(owner + " requires " + what, i)


def _flag(p, args, choices, required=None):
    key, i = _peek(p, choices)
    if not key or fields.keep_infix_line(p, i, required):
        if required:
            _missing(p, required, "a mode", i)
        return None
    p.pos = i+1
    args.append(_option(p, i))
    return key


def _label(p, owner, *, in_call=False):
    key, i = _peek(p)
    t = p.tokens[i]
    fields.keep_infix_line(p, i, owner, "a property name")
    reserved = key and key != owner and not (owner == "CLASS_SORT_KEY" and key == "DUP_COUNT")
    if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
            or not in_call and (reserved or i != p.pos and p._field_starts_statement(i))):
        _missing(p, owner, "a property name", i)
    p.pos = i
    return p._finish_node(ast.DfmPropertyLabel(p._parse_name(preserve_case=True)), i)


def _literal(p, owner, *, path=False):
    key, i = _peek(p)
    fields.keep_infix_line(p, i, owner, "a literal value")
    if key and p._compact_field_end(i, path=path) == i+1:
        _missing(p, owner, "a literal value", i)
    return p._located_literal_field(path=path, required=owner + " requires a literal value")


def _layer(p, owner):
    key, i = _peek(p)
    t = p.tokens[i]
    # SEED is itself a common layer name. A wrapped MASK or similar command
    # word can also be a layer if the next token resumes this operation.
    if (key == "SEED" or not key and t.type == T.IDENT and not p._field_definition(i)
            and p._field_starts_statement(i) and fields.head(p, p._next_non_newline_index(i+1), _FIELDS)):
        fields.keep_infix_line(p, i, owner, "a layer")
        p.pos = i+1
        return p._finish_node(ast.LayerRef(t.raw.upper()), i)
    if key:
        _missing(p, owner, "a layer", i)
    return fields.argument(p, _FIELDS, owner, "a layer", layer=True, keep_next=True)


def _number(p, owner, *, optional=False):
    if not optional and fields.head(p, i := p._next_non_newline_index(), _FIELDS):
        _missing(p, owner, "a numeric value", i)
    return fields.argument(p, _FIELDS, owner, "a numeric value", numeric=True, optional=optional, keep_next=True)


def _halo(p, key, args, seen):
    aggregate, i = _peek(p, _AGGREGATES)
    if aggregate:
        p.pos = i+1
        if not p._take_field_token(T.SYMBOL, "("):
            p._field_error(aggregate + " requires (")
        prop = _label(p, aggregate, in_call=True)
        if not p._take_field_token(T.SYMBOL, ")"):
            p._field_error(aggregate + " requires )")
        args.append(p._finish_node(ast.FuncCall(aggregate, [prop]), i))
    else:
        # A dimension separator is not a namespace qualifier.
        t = p.tokens[i]
        if t.type in {T.IDENT, T.NUMBER} and p.tokens[p._next_non_newline_index(i+1)].raw == "::":
            p.pos = i+1
            first = ast.NumberLiteral(t.value) if t.type == T.NUMBER else ast.LayerRef(t.value)
            args.append(p._finish_node(first, i))
        else:
            args.append(_number(p, key))
        j = p._next_non_newline_index()
        if p._take_field_token(T.SYMBOL, "::"):
            args.append(p._finish_node(ast.OperationClause("::"), j))
            args.append(_number(p, key))
    if _flag(p, args, _ORIGINS) == "FROM_EDGES":
        if len(args) > 2:
            p._field_error("FROM_EDGES requires a single halo dimension", i)
        seen.add("FROM_EDGES")


def _prop_name(p, args):
    if _take(p, "PROP_NAME"):
        args.append(_option(p, p.pos-1, [_label(p, "PROP_NAME")]))


def _target(p, args, capture, polygon, seen):
    args.append(_layer(p, "LAYER_TARGET"))
    if not polygon:
        if _take(p, "LAYER_NUMBER"):
            args.append(_option(p, p.pos-1, [_number(p, "LAYER_NUMBER")]))
        if capture:
            _flag(p, args, {"DONT_CARE"})
        value = _number(p, "LAYER_TARGET", optional=True)
        if value is not None:
            args.append(value)
        else:
            seen.add("NEEDS_DEFAULT_HALO")
        origin = _flag(p, args, _ORIGINS)
        if origin:
            seen.add(origin)
    for prop in ("DENSITY_PROP", "VERTEX_PROP"):
        if polygon and prop == "DENSITY_PROP" or not _take(p, prop):
            continue
        i, values = p.pos-1, []
        _prop_name(p, values)
        keep = "KEEP_ORIGINAL_VERTEX" if prop == "VERTEX_PROP" else "KEEP_ORIGINAL_DENSITY"
        if not polygon and (not capture or prop == "VERTEX_PROP") and _flag(p, values, {keep}):
            seen.add(keep)
        args.append(_option(p, i, values))


def _reference(p, args):
    key, i = _peek(p)
    has_input = key != "OUTREF_ALL"
    if has_input:
        args.append(_literal(p, "REFERENCE_LIB", path=True))
    seen = set()
    while True:
        key, i = _peek(p, _REFERENCE)
        if not key or fields.keep_infix_line(p, i, "REFERENCE_LIB"):
            break
        p.pos = i+1
        if key in seen or not has_input and key in {"OUTFILE_NEW", "OUTFILE_COMMON"}:
            p._field_error("Unexpected or repeated reference library option " + key, i)
        seen.add(key)
        value = _label(p, key) if key == "NEW_PAT_PROP" else _literal(p, key, path=True)
        args.append(_option(p, i, [value]))


def _clause(p, key, start, capture, polygon, seen):
    args = []
    if key in _SOURCES:
        args.append(_layer(p, key))
    elif key == "LAYER_TARGET":
        _target(p, args, capture, polygon, seen)
    elif key in {"PATTERN_HALO", "HALO"}:
        _halo(p, key, args, seen)
    elif key in {"MAX_SEARCH", "ALLOWED_SHIFT"}:
        args.append(_number(p, key))
        if _take(p, "SEARCH_LEVEL"):
            i = p.pos-1
            fields.phrase(p, ("EXACT",), "SEARCH_LEVEL")
            args.append(p._finish_node(ast.GeometryOption("SEARCH_LEVEL EXACT", []), i))
            seen.add("EXACT")
    elif key in {"MAX_LENGTH", "PATTERN_CGLOBAL", "PATTERN_ORIENT", "LAYER_CGLOBAL"}:
        args.append(_number(p, key))
        if key == "LAYER_CGLOBAL":
            args.append(_layer(p, key))
    elif key == "LAYER_REGION":
        args.append(_layer(p, key))
        _flag(p, args, {"DONTCARE", "CRITICAL", "KEEPOUT"}, key)
        args.append(_layer(p, key))
    elif key == "LAYER_PATTERN_MARKER":
        mode = _flag(p, args, _MARKERS)
        if mode in {"DRAWN_LAYER", "MATCHED_LAYER", None}:
            args.append(_layer(p, key))
        args.append(_literal(p, key))
    elif key == "OUTFILE":
        args.append(_literal(p, key, path=True))
        if capture:
            if _flag(p, args, {"OVERWRITE", "APPEND"}) == "APPEND":
                seen.add("APPEND")
        elif _take(p, "KEEP_ORIGINAL"):
            i, values = p.pos-1, []
            seen.add(_flag(p, values, {"SEED", "ALL"}, "KEEP_ORIGINAL") + "_ORIGINAL")
            args.append(_option(p, i, values))
    elif key == "REFERENCE_LIB":
        _reference(p, args)
    elif key in _LABELS:
        args.append(_label(p, key))
        if key == "SELECT_BY_PROP":
            _flag(p, args, {"MIN", "MAX"})
        elif key == "PATTERN_PROP":
            args.append(_number(p, key))
            _flag(p, args, {"FLOAT", "INTEGER"})
        elif key == "DUP_COUNT" and not capture and _take(p, "CLASS_SORT_KEY"):
            i, values = p.pos-1, [_label(p, "CLASS_SORT_KEY")]
            _flag(p, values, {"ASCENDING", "DESCENDING"})
            _flag(p, values, {"CONSISTENT"})
            args.append(_option(p, i, values))
    elif key in _CHOICES:
        _flag(p, args, _CHOICES[key], key)
    elif key == "OUTPUT":
        if _flag(p, args, {"ALL", "UNIQUE"}, key) == "UNIQUE":
            seen.add("UNIQUE")
            _flag(p, args, {"CONSISTENT"})
            _flag(p, args, {"NO_HIER"})
    elif key == "STORE_PATTERNS":
        if _flag(p, args, {"ONLY"}):
            seen.add("ONLY")
    elif key == "ADD_PROPERTY":
        dims = {"DIM_MIN_WIDTH"} if polygon else {"DIM_MIN_WIDTH", "DIM_MIN_SPACE", "DIM_MIN_C2C"}
        _flag(p, args, dims, key)
        fields.phrase(p, ("LAYER_TARGET",), key)
        args.append(_option(p, p.pos-1, [_layer(p, "LAYER_TARGET")]))
    elif key == "PATTERN_SYMMETRY":
        _prop_name(p, args)
    elif key in {"LAYER_EMPTY", "PATTERN_KEY", "PATTERN_NAME_PREFIX", "PATTERN_ATTR", "COMMENT"}:
        if key == "COMMENT" and p.tokens[p._next_non_newline_index()].type != T.STRING:
            p._field_error("COMMENT requires a quoted string")
        args.append(_literal(p, key))
        if key == "LAYER_EMPTY":
            _flag(p, args, {"DONT_CARE"})
        elif key == "PATTERN_NAME_PREFIX" and capture and _take(p, "NUM_START"):
            args.append(_option(p, p.pos-1, [_number(p, "NUM_START")]))
        elif key == "PATTERN_ATTR":
            quoted = p.tokens[p._next_non_newline_index()].type == T.STRING
            args.append(_literal(p, key) if quoted else _number(p, key))
            _flag(p, args, {"NUM", "STRING"})
    return _option(p, start, args)


def _check(p, op, capture, polygon, seen):
    # Source, target and search options can appear in either order.
    if "LAYER_TARGET" not in seen:
        p._field_error(op + " requires LAYER_TARGET")
    if polygon:
        return
    source, mask, halo, shift = (("LAYER_HOTSPOT", "LAYER_PATTERN_MASK", "PATTERN_HALO", "MAX_SEARCH")
                                 if capture else ("SEED", "LAYER_MASK", "HALO", "ALLOWED_SHIFT"))
    if mask in seen:
        if seen & {halo, shift, "MAX_LENGTH", "FROM_EDGES", "FROM_EXTENTS", "CLASSIFY_SEED"}:
            p._field_error("Incompatible mask and seed options")
    elif source not in seen or halo not in seen and "NEEDS_DEFAULT_HALO" in seen:
        p._field_error(op + " requires " + mask + " or " + source + " with " + halo)
    if (shift in seen and "FROM_EDGES" in seen or "EXACT" in seen and "MAX_LENGTH" in seen
            or shift not in seen and seen & {"KEEP_ORIGINAL_VERTEX", "KEEP_ORIGINAL_DENSITY"}
            or "CLASSIFY_SEED" in seen and seen & {"FROM_EDGES", shift}):
        p._field_error("Incompatible pattern search options")
    if ("APPEND" in seen and "STORE_PATTERNS" in seen or "ONLY" in seen and seen & {"OUTPUT", "OUTPUT_LAYER"}
            or "MATCH_ORIENT" in seen and "MATCH_ROTATION" in seen
            or "REFERENCE_LIB" in seen and seen & {"OUTFILE", "ALLOWED_SHIFT"}
            or seen & {"ALL_ORIGINAL", "SEED_ORIGINAL"} and "EXACT" not in seen
            or "ALL_ORIGINAL" in seen and "UNIQUE" in seen):
        p._field_error("Incompatible pattern output options")


def parse(p, loc, op_name) -> ast.DRCOp:
    capture = op_name == "DFM PATTERN CAPTURE"
    polygon = not capture and _take(p, "BY_POLYGON")
    allowed = _CAPTURE if capture else _POLYGON if polygon else _CLASSIFY
    modifiers = [_option(p, p.pos-1)] if polygon else []
    seen = set()
    try:
        while True:
            key, i = _peek(p)
            if not key or fields.keep_infix_line(p, i, op_name):
                break
            p.pos = i+1
            if key not in allowed or key in seen and (polygon or key not in _REPEAT):
                p._field_error("Unexpected or repeated pattern option " + key, i)
            seen.add(key)
            modifiers.append(_clause(p, key, i, capture, polygon, seen))
        _check(p, op_name, capture, polygon, seen)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, [], [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
