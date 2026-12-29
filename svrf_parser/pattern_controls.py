"""Dispatch pattern controls after their full operation head has been consumed."""

from . import ast, measurement_fields as fields
from .numeric_expression import integral_literal
from .pattern_match import PATTERN_OPTIONS
from .tokens import TokenType as T

_PUZZLE = "DFM PUZZLE ANALYZE"
_MARKERS = {"MARKER", "BBOX_MARKER", "DRAWN_MARKER", "MATCHED_MARKER", "XOR_MARKER", "PUZZLE_BOX_MARKER"}
_TRAITS = {"MATCH_ID", "MATCH_ORIENT", "PUZZLE_MATCH_RATIO", "PUZZLE_BOX_MATCH_RATIO"}
_KEYS = _MARKERS | {"MARKERS", "TOLERANCE", "LAYER_MAP_SPEC", "EXCLUDE_PATTERN_LAYERS", "FILTER",
                    "PROPERTIES", "TRAITS", "KEYS", "MAG", "MAGNIFICATION", "CENTER_SIZE",
                    "FIXED_LAYERS", "ONLY", "ALSO", "UNMERGED"}


def _require(p, symbol):
    if not p._take_field_token(T.SYMBOL, symbol):
        p._field_error("Expected " + symbol + " in " + _PUZZLE)


def _distance(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type != T.NUMBER:
        p._field_error("Expected a puzzle tolerance distance")
    p.pos = i + 1
    return p._finish_node(ast.NumberLiteral(p.tokens[i].value), i)


def _tolerance(p):
    items = []
    allowed = {"WINDOWS"}
    count = None
    limit = 9
    while not p._take_field_token(T.SYMBOL, "]"):
        i = p._next_non_newline_index()
        if not fields.head(p, i, allowed):
            p._field_error("Expected a puzzle tolerance window")
        key = p.tokens[i].value
        p.pos = i + 1
        _require(p, "(")
        start = p._next_non_newline_index()
        if key == "WINDOWS" and p.tokens[start].raw == "<":
            # Each row describes three positions, not three comparisons.
            args = []
            for _ in range(3):
                row = p._next_non_newline_index()
                _require(p, "<")
                distances = [_distance(p) for _ in range(3)]
                _require(p, ">")
                args.append(p._finish_node(ast.GeometryOption("WINDOW_ROW", distances), row))
            allowed.clear()
        elif key == "WINDOWS":
            count_at = start
            count = _distance(p)
            _require(p, "::")
            args = [p._finish_node(ast.BinaryOp("::", count, _distance(p)), start)]
            default = p._next_non_newline_index()
            if p._take_field_token(T.IDENT, "DEFAULT"):
                _require(p, "::")
                args.append(p._finish_node(ast.GeometryOption("DEFAULT", [_distance(p)]), default))
            allowed = {"CENTER", "CORNERS"}
        else:
            args = [_distance(p)]
            limit -= 1 if key == "CENTER" else 4
            allowed.remove(key)
        _require(p, ")")
        items.append(p._finish_node(ast.FuncCall(key, args), i))
    if count is not None and (not integral_literal(count) or not 1 <= count.value <= limit):
        p._field_error("Invalid puzzle window count", count_at)
    return items


def _puzzle_list(p, key):
    start = p._next_non_newline_index()
    _require(p, "[")
    items = []
    if key == "TOLERANCE":
        items = _tolerance(p)
    elif key == "MARKERS":
        # The FILTER examples use the older bracketed output syntax.
        i = p._next_non_newline_index()
        if p._take_field_token(T.IDENT, "BBOX"):
            item = ast.OperationClause("BBOX")
        elif fields.head(p, i, {"AS_MATCHED_XOR", "AS_MATCHED", "AS_DRAWN"}):
            p.pos = i + 1
            _require(p, "(")
            item = ast.FuncCall(p.tokens[i].value, [p._pattern_name()])
            _require(p, ")")
        else:
            p._field_error("Expected a puzzle marker")
        items.append(p._finish_node(item, i))
        _require(p, "]")
    else:
        while not p._take_field_token(T.SYMBOL, "]"):
            if items:
                p._take_field_token(T.SYMBOL, ",")
            i = p._next_non_newline_index()
            if key == "FIXED_LAYERS":
                items.append(p._pattern_name())
            elif fields.head(p, i, _TRAITS):
                p.pos = i + 1
                items.append(p._finish_node(ast.OperationClause(p.tokens[i].value), i))
            else:
                p._field_error("Expected a puzzle trait")
    if not items:
        p._field_error("Empty puzzle option list", p.pos-1)
    return p._finish_node(ast.BracketExpr(items), start)


def _puzzle(p, loc):
    start = p._next_non_newline_index()
    unmerged = p._take_field_token(T.IDENT, "UNMERGED")
    layer = fields.argument(p, _KEYS, _PUZZLE, "a pattern library layer", layer=True)
    if unmerged:
        layer = p._finish_node(ast.GeometryOption("UNMERGED", [layer]), start)
    clauses, seen = [], set()
    while fields.head(p, i := p._next_non_newline_index(), _KEYS):
        key = p.tokens[i].value
        slot = ("MARKER" if key in _MARKERS or key == "MARKERS" else
                "MAGNIFICATION" if key == "MAG" else "ONLY" if key == "ALSO" else key)
        if slot in seen or key == "UNMERGED":
            p._field_error("Duplicate or misplaced puzzle option")
        if key in _MARKERS and not unmerged:
            p._field_error("Expected UNMERGED before the pattern library")
        seen.add(slot)
        p.pos = i
        if key in PATTERN_OPTIONS and key != "TRAITS":
            clauses.append(p._pattern_clause(PATTERN_OPTIONS[key]))
            continue
        p.pos += 1
        args = []
        if key in {"MARKERS", "TRAITS", "TOLERANCE", "FIXED_LAYERS"}:
            args.append(_puzzle_list(p, key))
        elif key in {"XOR_MARKER", "PUZZLE_BOX_MARKER"}:
            _require(p, "(")
            args.append(p._pattern_name())
            _require(p, ")")
        elif key == "CENTER_SIZE":
            args.append(fields.argument(p, _KEYS, _PUZZLE, "a center size", numeric=True))
        clauses.append(p._finish_node(ast.DfmClause([key], args), i))
    if not {"MARKER", "TOLERANCE"} <= seen:
        p._field_error("Expected a puzzle marker and TOLERANCE")
    fields.no_extra_field(p, _PUZZLE)
    return ast.DRCOp(_PUZZLE, [layer], modifiers=clauses, **loc)


def parse(p, loc, op_name):
    if op_name == _PUZZLE:
        return _puzzle(p, loc)
    if op_name in {"DFM PATTERN ANALYZE", "DFM PATTERN EXPORT", "DFM PATTERN SMOOTH"}:
        from . import pattern_analyze as handler
    elif op_name in {"DFM PATTERN CLUSTER", "DFM PATTERN FILTER"}:
        from . import pattern_cluster as handler
    elif op_name in {"DFM PATTERN CAPTURE", "DFM PATTERN CLASSIFY"}:
        from . import pattern_capture as handler
    else:
        raise ValueError("Unknown pattern control: " + op_name)
    return handler.parse(p, loc, op_name)
