"""Geometric selection criteria and cell hierarchy limits."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

FILTER = "DFM FILTER"
BOUNDARY = "DFM CELLBOUNDARY"
OPS = {FILTER, BOUNDARY}

_BOUNDED = {"SHAPEAREA", "SHAPEPERIM", "EDGELENGTH", "SIZEX", "SIZEY",
            "EDGECOUNT", "ANGLEDCOUNT", "HOLECOUNT"}
_ORIENTATIONS = {"HORIZONTAL", "VERTICAL", "SQUARE"}
_SKEW_MODES = {"ALSO", "ONLY"}
_CRITERIA = _BOUNDED | {"ORIENTATION", "POLYGONS", "MULTIGONS"}
_FILTER_WORDS = _CRITERIA | _ORIENTATIONS | _SKEW_MODES | {"SKEW"}
_MODES = {"USER", "ALL"}
_BOUNDARY_WORDS = _MODES | {"DEPTH", "MINAREA"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _guard_argument(p, start, words):
    i = p._next_non_newline_index(start)
    # Do not let recovery for an unfinished group skip a later definition.
    if p.tokens[i].raw == "(" and fields.atom_end(p, i) is None:
        p.pos = i
        p._field_error("Expected ) after DFM argument", i)
    if i != start and fields.head(p, i, words) and not p._segmenter.starts_infix_line(i):
        p.pos = i
        p._field_error("Missing DFM argument before " + p.tokens[i].value, i)
    return i


def _choice(p, owner, choices):
    i = p._next_non_newline_index()
    label = " or ".join(sorted(choices))
    fields.keep_infix_line(p, i, owner, label)
    if not fields.head(p, i, choices):
        if p.tokens[i].type == T.IDENT and not p._field_definition(i) and not p._field_starts_statement(i):
            p.pos = i
        p._field_error(owner + " requires " + label, i)
    p.pos = i+1
    return p.tokens[i].value


def _criterion(p, key):
    if key == "ORIENTATION":
        direction = _choice(p, key, _ORIENTATIONS)
        return [p._finish_node(ast.GeometryOption(direction, []), p.pos-1)]
    if key not in _BOUNDED:
        return []
    args = []
    while True:
        i = p._next_non_newline_index()
        if p.tokens[i].raw not in _CMP:
            break
        if len(args) == 2:
            p.pos = i
            p._field_error(key + " accepts at most two bounds", i)
        _guard_argument(p, i+1, _FILTER_WORDS)
        args.append(fields.bound(p, i, _FILTER_WORDS, key, numeric=True, keep_next=True))
    if not args:
        _guard_argument(p, p.pos, _FILTER_WORDS)
        p._field_error(key + " requires a constraint", i)
    if key == "ANGLEDCOUNT" and fields.head(p, i, {"SKEW"}) and not fields.keep_infix_line(p, i, key):
        p.pos = i+1
        mode = _choice(p, "SKEW", _SKEW_MODES)
        args.append(p._finish_node(ast.GeometryOption("SKEW " + mode, []), i))
    return args


def _parse(p, loc, op_name):
    filtering = op_name == FILTER
    words = _FILTER_WORDS if filtering else _BOUNDARY_WORDS
    fields.resume_before_field(p, 1, words)
    start = _guard_argument(p, p.pos, words)
    layer = fields.argument(p, words, op_name, "an input layer", layer=True, keep_next=True)
    if filtering and p.tokens[start].raw == "(":
        # FILTER parentheses invert the selection. Keep an explicit group even
        # for a single layer, which the expression parser normally unwraps.
        layer = p._finish_node(ast.ConstrainedExpr(layer), start)

    modifiers, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        if not fields.head(p, i, words) or fields.keep_infix_line(p, i, op_name):
            break
        key = p.tokens[i].value
        p.pos = i+1
        if key in seen or (key in _MODES and seen & _MODES) or (filtering and key not in _CRITERIA):
            p._field_error("Unexpected or repeated " + key + " in " + op_name, i)
        seen.add(key)
        if filtering:
            args = _criterion(p, key)
        elif key in _MODES:
            args = []
        else:
            _guard_argument(p, p.pos, words)
            args = [fields.argument(p, words, key, "a numeric value", numeric=True, keep_next=True)]
        modifiers.append(p._finish_node(ast.GeometryOption(key, args), i))

    if filtering and not modifiers:
        p._field_error(FILTER + " requires a filter criterion", i)
    if p.tokens[p.pos].raw in _CMP:
        p._field_error("Unexpected constraint after " + op_name, p.pos)
    if p.tokens[p.pos].raw == "[":
        fields.reject_bracket_field(p, op_name)
    fields.no_extra_field(p, op_name)
    return ast.DRCOp(op_name, [layer], [], modifiers, **loc)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        return _parse(p, loc, op_name)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
