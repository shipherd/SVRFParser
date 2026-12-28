"""Single-layer selections with unordered input, measurement and option fields."""
from . import ast
from .exceptions import ParseError
from .measurement_fields import (argument, atom_end, bound, check_measurement_bounds, head, no_extra_field,
                                 phrase, recover_field_row, scalar_end)
from .offgrid import layer_lookup, selection_layer_kind
from .operation_schema import LENGTH_SELECTIONS, SELECTION_CONTRACTS, SCALAR_SELECTION_MEASURES
from .operation_sites import SELECTION_WORDS, candidate
from .numeric_expression import valid_layer_literal
from .scalar_values import scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OPS = SELECTION_CONTRACTS.keys()
_ERRORS = {"area": "Expected a nonnegative area", "perimeter": "Expected a nonnegative perimeter",
           "hole_count": "Expected a nonnegative integer hole count", "vertex_count": "Expected a nonnegative integer vertex count"}
_MISSING = {"area": "an area", "perimeter": "a perimeter", "vertex_count": "a vertex-count",
            "edge_length": "a length", "path_length": "a length"}
CMP = PARSER_SPEC.table("comparison_symbols")
_FLAGS = {"INNER", "EMPTY", "SINGULAR"}
_CHILD = {"ALSO", "PRECISE"}
_QUALIFIERS = _FLAGS | _CHILD
_ANGULAR = {"ANGULAR"}
_PATH_FIELDS = _ANGULAR | {"TOLERANCE"}
_RESERVED = _QUALIFIERS | (SELECTION_WORDS - {"PATH"})
START = SELECTION_WORDS | _FLAGS | _ANGULAR | {"NOT"}


def _next(p, i):
    return p._next_non_newline_index(i)


def _reserved(p, i):
    return head(p, i, _RESERVED) or (head(p, i, {"PATH"}) and p._segmenter.expression_head(i)[0] == "selection")


def _layer_end(p, i):
    t = p.tokens[i]
    if p._field_definition(i) or _reserved(p, i):
        return None
    if t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and t.value in p._segmenter.config.expression_operator_words:
        return None
    return atom_end(p, i)


def _bounds_end(p, i):
    end = None
    while p.tokens[i].raw in CMP:
        end = scalar_end(p, _next(p, i+1), _reserved)
        if end is None:
            break
        i = _next(p, end)
    return end


def _slot(p, i, *, holes, angular):
    if p.tokens[i].raw in CMP:
        return "bounds", _bounds_end(p, i)
    if angular and head(p, i, _ANGULAR):
        j = _next(p, i+1)
        if head(p, j, {"TOLERANCE"}):
            return "angular", _bounds_end(p, _next(p, j+1))
    if holes and head(p, i, _FLAGS):
        k = p.tokens[i].value
        if k != "SINGULAR":
            return k, i+1
        j = _next(p, i+1)
        if not head(p, j, {"ALSO"}):
            return k, None
        end = _next(p, j+1)
        return k, end+1 if head(p, end, {"PRECISE"}) else j+1
    return "layer", _layer_end(p, i)


def primary_at(p, start, *, left=False):
    h = candidate(p._selections, start)
    if h is None:
        return None
    i, seen = start, {"layer"} if left else set()
    # A qualified name or an entire parenthesized field may contain the
    # spelling of an earlier primary. Only a head at a field boundary counts.
    while i < h or p.tokens[i+1].raw in {":", "::"}:
        k, stop = _slot(p, i, holes=True, angular=True)
        if k in seen or stop is None:
            return None
        seen.add(k)
        i = _next(p, stop)
        if i > h:
            h = candidate(p._selections, i)
            if h is None:
                return None
    kind, words, end = p._segmenter.expression_head(h)
    if kind != "selection" or p.tokens[end].raw in {":", "::"} or p._field_definition(h):
        return None
    if words != ("HOLES",) and seen & _FLAGS:
        return None
    if "angular" in seen and words[-2:] != ("PATH", "LENGTH"):
        return None
    # A self-contained primary on the next row cannot claim a comparison
    # belonging to the current expression, e.g. INTERACT (...) == n.
    if left and start < h and p.tokens[h-1].type == T.NEWLINE and separate(p, h, h):
        return None
    scalar = words[0] in SCALAR_SELECTION_MEASURES or words == ("NOT", "LENGTH")
    if start == h and not left and scalar and p.tokens[end].raw == "(":
        # Scalar calls also occur in otherwise untyped assignments.
        if p.tokens[_next(p, end+1)].raw == ")":
            return None
        if p.tokens[end-1].end_offset == p.tokens[end].offset:
            stop = atom_end(p, end)
            if stop is not None and p.tokens[_next(p, stop)].raw not in CMP:
                return None
    return h


def separate(p, i, h, *, after_selection=False):
    if not i or (p.tokens[i-1].type != T.NEWLINE and not (i == h and after_selection)):
        return False
    _, words, end = p._segmenter.expression_head(h)
    needs_bounds = SELECTION_CONTRACTS[" ".join(words)].min_constraints
    seen, s = set(), i
    while p.tokens[s].type != T.EOF:
        if s == h:
            stop = end
        else:
            if s > h and p.tokens[s-1].type == T.NEWLINE and p._segmenter.starts_infix_line(s):
                return False
            k, stop = _slot(p, s, holes=words == ("HOLES",), angular=words[-2:] == ("PATH", "LENGTH"))
            if stop is None or k in seen:
                return False
            seen.add(k)
        if s >= h and "layer" in seen and (not needs_bounds or "bounds" in seen):
            return True
        s = _next(p, stop)
    return False


def parse(p, h, left=None):
    try:
        return _parse(p, h, left)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def _parse(p, h, layer):
    _, words, end = p._segmenter.expression_head(h)
    op = " ".join(words)
    path = words[-2:] == ("PATH", "LENGTH")
    fields = _PATH_FIELDS if path else _QUALIFIERS
    cs, flags, used = [], [], set()
    while True:
        i = _next(p, p.pos)
        if i == h:
            p.pos = end
            continue
        if i > h and i and p.tokens[i-1].type == T.NEWLINE:
            other = primary_at(p, i)
            if other is not None and separate(p, i, other):
                break
        if p.tokens[i].raw in CMP:
            if cs and i != p.pos and p._segmenter.starts_infix_line(i):
                break
            cs.append(bound(p, i, fields, op, numeric=True, keep_next=i > h))
            continue
        if path and head(p, i, _ANGULAR):
            if "angular" in used:
                p._field_error("Repeated ANGULAR TOLERANCE in "+op, i)
            used.add("angular")
            p.pos = i+1
            phrase(p, ("TOLERANCE",), "ANGULAR")
            j = _next(p, p.pos)
            if p.tokens[j].raw not in CMP:
                p._field_error("ANGULAR TOLERANCE requires an angle constraint", j)
            angles = []
            while p.tokens[j].raw in CMP:
                if angles and j != p.pos and p._segmenter.starts_infix_line(j):
                    break
                angles.append(bound(p, j, fields, "ANGULAR TOLERANCE", numeric=True, keep_next=True))
                j = _next(p, p.pos)
            flags.append(p._finish_node(ast.GeometryOption("ANGULAR TOLERANCE", angles), i))
            continue
        if not path and head(p, i, _QUALIFIERS):
            k = p.tokens[i].value
            if i > h and i != p.pos and (p._segmenter.starts_infix_line(i) or
                    (k == "EMPTY" and (j := _next(p, i+1)) == i+1 and _layer_end(p, j) is not None and layer is not None)):
                break
            if op != "HOLES" or k in _CHILD or k in used:
                p._field_error("Unexpected or repeated "+k+" in "+op, i)
            used.add(k)
            p.pos = i+1
            args = []
            if k == "SINGULAR":
                phrase(p, ("ALSO",), k)
                k = "SINGULAR ALSO"
                j = _next(p, p.pos)
                if head(p, j, {"PRECISE"}):
                    p.pos = j+1
                    args.append(p._finish_node(ast.GeometryOption("PRECISE", []), j))
            flags.append(p._finish_node(ast.GeometryOption(k, args), i))
            continue
        if layer is not None:
            break
        if p.tokens[i].raw == "(" and p.tokens[_next(p, i+1)].raw == ")":
            p._field_error(op+" requires an input layer", i)
        stop = _layer_end(p, i)
        if stop is None:
            break
        nxt = _next(p, stop)
        if i < h or p.tokens[nxt].raw in CMP or head(p, nxt, _ANGULAR if path else _FLAGS) or (
                p.tokens[stop].type in {T.NEWLINE, T.EOF} or p.tokens[stop].raw in {"}", ")"}):
            p.pos = i
        layer = argument(p, (), op, "an input layer", layer=True, keep_next=i > h)
    if layer is None:
        p._field_error(op+" requires an input layer")
    spec = SELECTION_CONTRACTS[op]
    if spec.min_constraints and not cs:
        p._field_error(op+" requires "+_MISSING[spec.selection_measure]+" constraint")
    return ast.DRCOp(op, [layer], cs, flags, **p._loc(p.tokens[h]))


def check_tail(p, op):
    try:
        no_extra_field(p, op)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def fact_fields(node):
    yield "layer", node.operands[0]
    for c in node.constraints:
        yield "scalar", c.value
    for f in node.modifiers:
        if f.kind == "ANGULAR TOLERANCE":
            for c in f.arguments:
                yield "scalar", c.value


def validate(v, node, scope):
    layer = node.operands[0]
    measure = SELECTION_CONTRACTS[node.op].selection_measure
    if node.op in LENGTH_SELECTIONS:
        _validate_length(v, node, layer, scope, path=measure == "path_length")
        return
    if isinstance(layer, ast.NumberLiteral) and not valid_layer_literal(layer):
        v.error("semantic.polygon_selection.layer_number", "Original layer number must be an integer from 0 to 1048575", layer)
    elif layer_lookup(v, scope)(layer) in {"edge", "error"}:
        v.error("semantic.polygon_selection.layer_kind", node.op+" requires a polygon layer", layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    integer = measure in {"hole_count", "vertex_count"}
    check_measurement_bounds(v, node.constraints, lookup, "semantic.polygon_selection."+("count" if integer else measure),
                             _ERRORS[measure]+"; < 0 is not permitted", "semantic.polygon_selection.interval", integer=integer)
    for f in node.modifiers:
        if isinstance(f, ast.GeometryOption) and f.kind == "SINGULAR ALSO" and f.arguments and (node.constraints or len(node.modifiers) > 1):
            v.error("semantic.polygon_selection.precise", "PRECISE excludes INNER, EMPTY and area constraints", f.arguments[0])


def _validate_length(v, node, layer, scope, *, path):
    family = "semantic.path_length." if path else "semantic.edge_length."
    allow_polygon = not path or node.op == "NOT PATH LENGTH" or bool(node.modifiers)
    kind = selection_layer_kind(v, scope, layer)
    if kind == "error" or path and kind == "original" or kind == "polygon" and not allow_polygon:
        required = ("an original layer or layer set, or a derived polygon or edge layer" if not path else
                    "a derived edge or polygon layer" if allow_polygon else "a derived edge layer")
        v.error(family+"layer_kind", node.op+" requires "+required, layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for domain, constraints in [("length", node.constraints), *(("angle", f.arguments) for f in node.modifiers)]:
        check_measurement_bounds(v, constraints, lookup, family+domain, "Expected a nonnegative "+domain+"; < 0 is not permitted",
                                 family+domain+"_interval")
