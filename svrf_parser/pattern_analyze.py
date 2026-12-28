"""DFM PATTERN symmetry analysis, library export and jog smoothing."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .tokens import TokenType as T

_ANALYZE = "DFM PATTERN ANALYZE"
_EXPORT = "DFM PATTERN EXPORT"
_SMOOTH = "DFM PATTERN SMOOTH"
_CLASSIFY = {"MARKER_ALL", "MARKER_REP", "BBOX_REP_UNMERGED", "PATTERN_SVRF"}
_OUTPUTS = _CLASSIFY | {
    "PATTERN_ALL", "MARKER_AXIS_X", "MARKER_AXIS_Y", "MARKER_CENTER", "MASK_CENTER",
    *(base + "_" + axis for base in ("PATTERN_ALL", "DIFF_ALL", "MARKER_ALL")
      for axis in ("180", "90", "X", "Y")),
}
_MODES = {"MASK", "MARKER"}
_LOCAL = {"FILE", "GUIDE", "VARIABLES"}
_FORMATS = {"PMDB", "EMBEDDED"}
_EXPORT_FIELDS = _FORMATS | {"SPEC_NAME", "OVERWRITE"}
_SMOOTH_FIELDS = {"MAX_JOG", "MEASURE", "ALL"}


def _take(p, choices, op, required=None):
    i = p._next_non_newline_index()
    if fields.keep_infix_line(p, i, op, required):
        return None
    if fields.head(p, i, choices):
        p.pos = i+1
        return i
    if required:
        p._field_error(op + " requires " + required, i)
    return None


def _option(p, i, args=()):
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, list(args)), i)


def _reject_field(p, keys, owner):
    # An invalid continuation belongs to this operation, not the next statement.
    i = p._next_non_newline_index()
    if fields.head(p, i, keys) and not fields.keep_infix_line(p, i, owner):
        p.pos = i+1
        if p.tokens[i].value == "VARIABLES" and p.tokens[p._next_non_newline_index()].raw == "[":
            p.pos = p._next_non_newline_index()
            fields.reject_bracket_field(p, "A repeated VARIABLES clause")
        p._field_error("Unexpected or repeated option after " + owner, i)


def _number(p, keys, option):
    _reject_field(p, keys, option)
    return fields.argument(p, keys, option, "a numeric value", numeric=True, keep_next=True)


def _symbol(p, symbol):
    if not p._take_field_token(T.SYMBOL, symbol):
        fields.keep_infix_line(p, p._next_non_newline_index(), _ANALYZE, symbol)
        p._field_error(_ANALYZE + " requires " + symbol)
    return p._finish_node(ast.OperationClause(symbol), p.pos-1)


def _capture(p, *, guide=False):
    start = p._next_non_newline_index()
    opening = _symbol(p, "(")
    i = _take(p, {"GUIDE"}, _ANALYZE, "GUIDE") if guide else _take(p, _MODES, _ANALYZE, "MASK or MARKER")
    mode = p.tokens[i].value
    args = []
    if mode == "MARKER" or mode == "MASK" and p.tokens[p._next_non_newline_index()].raw != ")":
        args.append(_number(p, _MODES, mode))
    option = _option(p, i, args)
    closing = _symbol(p, ")")
    return p._finish_node(ast.DfmClause([], [opening, option, closing]), start)


def _local_name(p, *, layer=False, variable=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if not variable:
        fields.keep_infix_line(p, i, "PATTERN_SVRF", "a local SVRF name")
    if (t.type not in {T.IDENT, T.STRING} or not t.value
            or not variable and (p._field_definition(i) or i != p.pos and p._field_starts_statement(i))):
        p._field_error("Expected a local SVRF name", i)
    p.pos = i+1
    if layer and t.type == T.IDENT:
        return p._finish_node(ast.LayerRef(t.raw.upper()), i)
    return p._finish_node(ast.StringLiteral(t.value), i)


def _file(p, start):
    args = [_local_name(p), _symbol(p, "(")]
    # A spaced colon separates input bindings from the local output, not a namespace.
    while True:
        args.append(_local_name(p, layer=True))
        i = p._next_non_newline_index()
        if p.tokens[i].raw == ":":
            break
    colon = p.tokens[i]
    if (p.tokens[p.pos-1].end_offset == colon.offset
            or p.tokens[p._next_non_newline_index(i+1)].offset == colon.end_offset):
        p._field_error("Local SVRF requires whitespace around ':'", i)
    args.extend([_symbol(p, ":"), _local_name(p), _symbol(p, ")")])
    return p._finish_node(ast.DfmClause(["FILE"], args), start)


def _variables(p, start):
    opening = p._next_non_newline_index()
    if not p._take_field_token(T.SYMBOL, "["):
        p._field_error("VARIABLES requires [")
    # Do not claim a following assignment when the binding list is unterminated.
    j, first_line = p.pos, None
    while (p.tokens[j].type not in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
           and p.tokens[j].raw not in {"[", "]", "{", "}"}):
        if first_line is None and p.tokens[j].type == T.NEWLINE:
            first_line = j
        j += 1
    if p.tokens[j].raw != "]":
        end = first_line if first_line is not None else j
        t = p.tokens[opening]
        raise ParseError("VARIABLES requires ]", t.line, t.col, t, recovery_end=end, recovery_limit=end)
    bindings = []
    try:
        while True:
            i = p._next_non_newline_index()
            target = _local_name(p, variable=True)
            if not p._take_field_token(T.SYMBOL, "="):
                p._field_error("Expected = in VARIABLES")
            value = _number(p, _LOCAL, "VARIABLES")
            bindings.append(p._finish_node(ast.EquationAssignment(target, value), i))
            if p._take_field_token(T.SYMBOL, "]"):
                break
    except ParseError as error:
        # Assignment-shaped bindings are never independent statements.
        error.recovery_end = error.recovery_limit = j+1
        raise
    values = p._finish_node(ast.BracketExpr(bindings), opening)
    return p._finish_node(ast.DfmClause(["VARIABLES"], [values]), start)


def _local_svrf(p, operands):
    if not fields.head(p, p._next_non_newline_index(), {"FILE"}):
        operands.append(_local_name(p, layer=True))
        operands.append(_capture(p, guide=True))
    i = _take(p, {"FILE"}, "PATTERN_SVRF", "FILE")
    modifiers = [_file(p, i)]
    if (i := _take(p, {"VARIABLES"}, "PATTERN_SVRF")) is not None:
        modifiers.append(_variables(p, i))
    return operands, modifiers


def _analyze(p):
    output = _take(p, _OUTPUTS, _ANALYZE, "an output type")
    kind = p.tokens[output].value
    operands = [_option(p, output)]
    while True:
        i = p._next_non_newline_index()
        if (len(operands) == 3 and kind not in _CLASSIFY
                or p.tokens[i].raw == "(" and fields.head(p, p._next_non_newline_index(i+1), _MODES)):
            if len(operands) < 3:
                p._field_error(_ANALYZE + " requires target and capture layers", i)
            capture = _capture(p)
            if kind == "PATTERN_SVRF":
                operands.append(capture)
                return _local_svrf(p, operands)
            return operands, [capture]

        # A capture layer immediately followed by '(' is not a function call.
        if p.tokens[i].type == T.IDENT and not p._field_definition(i) and not fields.head(p, i, _OUTPUTS):
            end = fields.atom_end(p, i)
            j = p._next_non_newline_index(end) if end is not None else i
            # A wrapped target like MASK can also start a specification.
            if i != p.pos and p._field_starts_statement(i) and p.tokens[j].type == T.IDENT:
                after = fields.atom_end(p, j)
                if after is not None and not p._field_definition(j):
                    j = p._next_non_newline_index(after)
            if p.tokens[j].raw == "(":
                p.pos = i
                operands.append(p._finish_node(ast.LayerRef(p._parse_name()), i))
                continue
        operands.append(fields.argument(p, _OUTPUTS, _ANALYZE, "a layer", layer=True, keep_next=True))


def _literal(p, *, spec=False):
    i = p._next_non_newline_index()
    owner = "SPEC_NAME" if spec else _EXPORT
    label = "a specification name" if spec else "a filename"
    fields.keep_infix_line(p, i, owner, label)
    if fields.head(p, i, _EXPORT_FIELDS) and p._compact_field_end(i, path=not spec) == i+1:
        _reject_field(p, _EXPORT_FIELDS, owner)
    value = p._located_literal_field(path=not spec, required=owner + " requires " + label)
    if not value.value or spec and not all(c.isascii() and (c.isalnum() or c == "_") for c in value.value):
        p._field_error("Invalid specification name" if spec else "Empty filename", i)
    return value


def _export(p):
    i = _take(p, _FORMATS, _EXPORT, "PMDB or EMBEDDED")
    fmt = _option(p, i)
    _reject_field(p, _EXPORT_FIELDS, _EXPORT)
    library = fields.argument(p, _EXPORT_FIELDS, _EXPORT, "a library layer", layer=True, keep_next=True)
    start = p._next_non_newline_index()
    # Positional DFM literals must not inherit the layer role of the operands.
    modifiers = [p._finish_node(ast.DfmClause([], [_literal(p)]), start)]
    if fmt.kind == "EMBEDDED" and (i := _take(p, {"SPEC_NAME"}, _EXPORT)) is not None:
        modifiers.append(p._finish_node(ast.DfmClause(["SPEC_NAME"], [_literal(p, spec=True)]), i))
    if (i := _take(p, {"OVERWRITE"}, _EXPORT)) is not None:
        modifiers.append(_option(p, i))
    return [fmt, library], modifiers


def _smooth(p):
    _reject_field(p, _SMOOTH_FIELDS, _SMOOTH)
    library = fields.argument(p, _SMOOTH_FIELDS, _SMOOTH, "a library layer", layer=True, keep_next=True)
    modifiers = []
    if (i := _take(p, {"MAX_JOG"}, _SMOOTH)) is not None:
        modifiers.append(_option(p, i, [_number(p, _SMOOTH_FIELDS, "MAX_JOG")]))
    if (i := _take(p, {"MEASURE"}, _SMOOTH)) is not None:
        _reject_field(p, {"MEASURE", "MAX_JOG"}, "MEASURE")
        j = _take(p, {"ALL"}, "MEASURE", "ALL")
        modifiers.append(_option(p, i, [_option(p, j)]))
    return [library], modifiers


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        if op_name == _ANALYZE:
            operands, modifiers = _analyze(p)
            keys = _OUTPUTS | _LOCAL
        elif op_name == _EXPORT:
            operands, modifiers = _export(p)
            keys = _EXPORT_FIELDS
        else:
            operands, modifiers = _smooth(p)
            keys = _SMOOTH_FIELDS
        _reject_field(p, keys, op_name)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], modifiers, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
