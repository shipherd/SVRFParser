"""Count nearby rectangles, keeping the count and the SPACE interval independent."""
from . import ast
from .exceptions import ParseError
from .measurement_fields import (argument, atom_end, bound, check_measurement_bounds, head, phrase,
                                 recover_field_row, scalar_end)
from .offgrid import layer_lookup
from .operation_sites import candidate
from .numeric_expression import valid_layer_literal
from .scalar_values import scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OPS = {"WITH NEIGHBOR", "NOT WITH NEIGHBOR"}
CMP = PARSER_SPEC.table("comparison_symbols")
_OPTIONS = {"SPACE", "SQUARE", "CENTERS", "CONNECTED", "INSIDE", "NOT"}
START = _OPTIONS | {"WITH"}
_OUTPUT = {"TIE", "REGION"}
_AXIS = {"ORTHOGONAL", "OCTAGONAL"}
_CHILD = _OUTPUT | _AXIS | {"ONLY"}


def _option(p, i):
    if not head(p, i, _OPTIONS):
        return None
    k = p.tokens[i].value
    if k in {"NOT", "INSIDE"}:
        word = "CONNECTED" if k == "NOT" else "OF"
        if not head(p, p._next_non_newline_index(i+1), {word}):
            return None
        return "NOT CONNECTED" if k == "NOT" else "INSIDE OF LAYER"
    return k


def _reserved(p, i):
    return _option(p, i) or head(p, i, _CHILD | {"WITH", "NOT"})


def _layer_end(p, i):
    t = p.tokens[i]
    if _reserved(p, i) or p._field_definition(i):
        return None
    if t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and (
            t.value in p._segmenter.config.expression_operator_words or t.value == "NET"):
        return None
    return atom_end(p, i)


def _next(p, i):
    return p._next_non_newline_index(i)


def _slot(p, i):
    """Read a field boundary without constructing nodes or moving the parser."""
    k = _option(p, i)
    j = _next(p, i+1)
    if k == "SPACE" or p.tokens[i].raw in CMP:
        n, end = 0, None
        j = j if k else i
        while p.tokens[j].raw in CMP:
            end = scalar_end(p, _next(p, j+1), _reserved)
            if end is None:
                return k or "count", None, 0
            n += 1
            j = _next(p, end)
        return k or "count", end, n
    if k == "INSIDE OF LAYER":
        j = _next(p, j+1)
        end = atom_end(p, _next(p, j+1)) if head(p, j, {"LAYER"}) else None
    elif k == "CENTERS":
        end = i+1
        if head(p, j, _OUTPUT):
            end = j+1
            j = _next(p, end)
        if head(p, j, _AXIS):
            j = _next(p, j+1)
            end = j+1 if head(p, j, {"ONLY"}) else None
    elif k:
        end = j+1 if k == "NOT CONNECTED" else i+1
    else:
        end = _layer_end(p, i)
    return k or "layer", end, 0


def primary_at(p, start, *, left=False):
    primary = candidate(p._neighbors, start)
    if primary is None:
        return None
    kind, _, end = p._segmenter.expression_head(primary)
    if kind != "neighbor" or p.tokens[end].raw in {":", "::"} or p._field_definition(primary):
        return None
    i, layers, seen = start, int(left), set()
    while i < primary:
        k, end, _ = _slot(p, i)
        if end is None or k in seen:
            return None
        if k == "layer":
            layers += 1
            if layers > 2:
                return None
        else:
            seen.add(k)
        i = _next(p, end)
    return primary if i == primary else None


def separate(p, i, primary, *, after_selection=False):
    if not i or (p.tokens[i-1].type != T.NEWLINE and not (after_selection and i == primary)):
        return False
    s, layers, count, space = i, 0, False, 0
    seen = set()
    while True:
        if s == primary:
            _, _, end = p._segmenter.expression_head(s)
        else:
            if s > primary and p.tokens[s-1].type == T.NEWLINE and p._segmenter.starts_infix_line(s):
                return False
            k, end, n = _slot(p, s)
            if end is None or k in seen:
                return False
            if k == "layer":
                layers += 1
                if layers > 2:
                    return False
            else:
                seen.add(k)
            count |= k == "count"
            if k == "SPACE":
                space = n
        # Two explicit inputs leave no slot for the preceding expression, even
        # when the count, primary and layers occupy different physical lines.
        same_row = p.tokens[i].line == p.tokens[primary].line and (i == primary or p.tokens[i].line == p.tokens[s].line)
        if s >= primary and (layers == 2 or layers and same_row) and space and (count or space > 1):
            return True
        s = _next(p, end)
        if p.tokens[s].type == T.EOF:
            return False


def _split(bounds):
    ops = [b.op for b in bounds]
    for n in (2, 1):
        def interval(group):
            return len(group) == 1 or len(group) == 2 and {w[0] for w in group} == {"<", ">"}
        if n < len(ops) and interval(ops[:n]) and interval(ops[n:]) and (n == 2 or ops[0] in {"<", "<=", "=="}):
            return n
    return 0


def parse(p, primary, left=None):
    try:
        return _parse(p, primary, left)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def _parse(p, primary, left):
    _, words, primary_end = p._segmenter.expression_head(primary)
    op = " ".join(words)
    layers, count, fields = ([] if left is None else [left]), [], []
    seen = set()
    space = None
    while True:
        i = _next(p, p.pos)
        if i == primary:
            p.pos = primary_end
            continue
        nxt = primary_at(p, i) if i > primary and i != p.pos else None
        if nxt is not None and separate(p, i, nxt):
            break
        k = _option(p, i)
        if k or p.tokens[i].raw in CMP:
            k = k or "count"
            if k in seen:
                p._field_error("Repeated "+k+" in "+op, i)
            seen.add(k)
            if k in {"SPACE", "count"}:
                j = i if k == "count" else _next(p, i+1)
                if p.tokens[j].raw not in CMP:
                    p.pos = i+1
                    p._field_error("SPACE requires a distance constraint", j)
                bs = []
                while p.tokens[j].raw in CMP:
                    if bs and j > primary and j != p.pos:
                        other = primary_at(p, j)
                        if other is not None and separate(p, j, other):
                            break
                    if _reserved(p, _next(p, j+1)):
                        p.pos = j+1
                        p._field_error(k+" requires a constraint value")
                    bs.append(bound(p, j, (), k, numeric=True))
                    j = _next(p, p.pos)
                if k == "count":
                    count = bs
                else:
                    space = p._finish_node(ast.GeometryOption(k, bs), i)
                    fields.append(space)
                continue
            p.pos = i+1
            args = []
            if k == "INSIDE OF LAYER":
                phrase(p, ("OF", "LAYER"), k)
                j = _next(p, p.pos)
                end = atom_end(p, j)
                if end is not None and (p.tokens[end].type in {T.NEWLINE, T.EOF} or
                                        p.tokens[end].raw in {"}", ")"} or _option(p, end)):
                    p.pos = j
                args.append(argument(p, (), k, "a restriction layer", layer=True))
            elif k == "NOT CONNECTED":
                phrase(p, ("CONNECTED",), k)
            elif k == "CENTERS":
                j = _next(p, p.pos)
                if head(p, j, _OUTPUT):
                    if words[0] == "NOT":
                        p._field_error("Only WITH NEIGHBOR accepts CENTERS TIE or REGION", j)
                    p.pos = j+1
                    args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
                j = _next(p, p.pos)
                if head(p, j, _AXIS):
                    p.pos = j+1
                    phrase(p, ("ONLY",), "CENTERS alignment")
                    args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value+" ONLY", []), j))
            fields.append(p._finish_node(ast.GeometryOption(k, args), i))
            continue
        if head(p, i, _CHILD):
            p._field_error("Unexpected center qualifier in "+op, i)
        end = _layer_end(p, i)
        if end is None:
            break
        if i != p.pos and i > primary and p._segmenter.starts_infix_line(i) and not _option(p, end):
            break
        if len(layers) == 2:
            if i == p.pos and not p._field_starts_statement(i):
                p._field_error(op+" accepts at most two input layers", i)
            break
        if i != p.pos and i > primary and p._field_starts_statement(i) and not (
                _option(p, _next(p, end)) or p.tokens[_next(p, end)].raw in CMP):
            break
        p.pos = i
        layers.append(argument(p, (), op, "an input layer", layer=True))
    if space and not count and (n := _split(space.arguments)):
        count = space.arguments[n:]
        del space.arguments[n:]
        last = space.arguments[-1]
        space.set_span(space.line, space.col, last.end_line, last.end_col, space.start_offset, last.end_offset,
                       p._slice(space.start_offset, last.end_offset))
    missing = "an input layer" if not layers else "a count constraint" if not count else "SPACE and a distance constraint" if not space else None
    if missing:
        p._field_error(op+" requires "+missing)
    return ast.DRCOp(op, layers, count, fields, **p._loc(p.tokens[primary]))


def fact_fields(node):
    for layer in node.operands:
        yield "layer", layer
    for c in node.constraints:
        yield "scalar", c.value
    for f in node.modifiers:
        if f.kind == "INSIDE OF LAYER":
            yield "layer", f.arguments[0]
        elif f.kind == "SPACE":
            for c in f.arguments:
                yield "scalar", c.value


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    kind = layer_lookup(v, scope)
    for role, layer in fact_fields(node):
        if role != "layer":
            continue
        if isinstance(layer, ast.NumberLiteral) and not valid_layer_literal(layer):
            v.error("semantic.neighbor.layer_number", "Original layer number must be an integer from 0 to 1048575", layer)
        elif kind(layer) in {"edge", "error"}:
            v.error("semantic.neighbor.layer_kind", node.op+" requires polygon layers", layer)
    mode = None
    for f in node.modifiers:
        if f.kind in {"CONNECTED", "NOT CONNECTED", "INSIDE OF LAYER"}:
            if mode is not None:
                v.error("semantic.neighbor.mode", "Specify either a restriction layer or one connectivity mode", f)
            mode = f.kind
    space = next(f.arguments for f in node.modifiers if f.kind == "SPACE")
    for cs, counting in ((node.constraints, True), (space, False)):
        check_measurement_bounds(v, cs, lookup, "semantic.neighbor.count" if counting else "semantic.neighbor.distance",
                                 "Expected a nonnegative integer count; < 0 is not permitted" if counting else
                                 "Expected a nonnegative distance; < 0 is not permitted", "semantic.neighbor.interval", integer=counting)
    if len(space) == 1 and space[0].op in {">", ">=", "!="}:
        v.error("semantic.neighbor.space", "A single SPACE bound must be <, <= or ==", space[0])
