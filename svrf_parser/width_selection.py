"""Polygon regions selected by one width constraint (including its complement)."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, bound, check_measurement_bounds, no_extra_field, recover_field_row, scalar_end
from .offgrid import layer_lookup
from .numeric_expression import valid_layer_literal
from .scalar_values import scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

OPS = {"WITH WIDTH", "NOT WITH WIDTH"}
START = {"WITH", "NOT"}
CMP = PARSER_SPEC.table("comparison_symbols")


def _head(p, i):
    if p.tokens[i].type == T.IDENT and p.tokens[i].value in START:
        kind, words, end = p._segmenter.expression_head(i)
        if kind == "width" and p.tokens[end].raw not in {":", "::"} and not p._field_definition(i):
            return " ".join(words), end
    return None


def _layer_end(p, i):
    return None if _head(p, i) or p._field_definition(i) else atom_end(p, i)


def _bounds_end(p, i):
    end = None
    while p.tokens[i].raw in CMP:
        end = scalar_end(p, p._next_non_newline_index(i+1), _head)
        if end is None:
            break
        i = p._next_non_newline_index(end)
    return end


def separate_row(p, i):
    """A new complete row, or a prefix with its own layer and bound, owns its input."""
    if not i or p.tokens[i-1].type != T.NEWLINE:
        return False
    if h := _head(p, i):
        source = p._next_non_newline_index(h[1])
        end = _layer_end(p, source)
        if end is not None and p.tokens[p._next_non_newline_index(end)].raw in CMP:
            return True
    line = p.tokens[i].line
    seen = set()
    while len(seen) < 3 and p.tokens[i].line == line:
        if h := _head(p, i):
            k, end = "op", h[1]
        elif p.tokens[i].raw in CMP:
            k, end = "bounds", _bounds_end(p, i)
        else:
            k, end = "layer", _layer_end(p, i)
        if k in seen or end is None or p.tokens[end-1].line != line:
            return False
        seen.add(k)
        i = end
    return len(seen) == 3


def primary_at(p, i, *, left=False):
    if _head(p, i):
        return i
    if p.tokens[i].raw in CMP:
        end = _bounds_end(p, i)
        if end is not None:
            j = p._next_non_newline_index(end)
            if _head(p, j) and not separate_row(p, j):
                return j
            if not left and (end := _layer_end(p, j)) is not None:
                j = p._next_non_newline_index(end)
                if _head(p, j) and not separate_row(p, j):
                    return j
    return None


def parse(p, primary, layer=None):
    try:
        return _parse(p, primary, layer)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def _parse(p, primary, layer):
    op, end = _head(p, primary)
    constraints = []
    while True:
        i = p._next_non_newline_index()
        if i == primary:
            p.pos = end
            continue
        if i > primary and layer is not None and constraints:
            break
        if i > primary and separate_row(p, i):
            p._field_error(op + (" requires an input layer" if layer is None else " requires a width constraint"), i)
        if p.tokens[i].raw in CMP and not constraints:
            while p.tokens[i].raw in CMP:
                if constraints and i > primary and separate_row(p, i):
                    break
                constraints.append(bound(p, i, (), op, numeric=True, keep_next=i > primary))
                i = p._next_non_newline_index()
        elif layer is None and not _head(p, i):
            # A bare name such as MASK may start a statement, but its following
            # comparator or already-located primary makes this input unambiguous.
            stop = _layer_end(p, i)
            if stop is not None and (i < primary or p.tokens[p._next_non_newline_index(stop)].raw in CMP):
                p.pos = i
            layer = argument(p, (), op, "an input layer", layer=True, keep_next=True)
        else:
            p._field_error(op + (" requires an input layer" if layer is None else " requires a width constraint"), i)
    return ast.DRCOp(op, [layer], constraints, [], **p._loc(p.tokens[primary]))


def check_tail(p, op):
    try:
        no_extra_field(p, op)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def fact_fields(node):
    for layer in node.operands:
        yield "layer", layer
    for constraint in node.constraints:
        yield "scalar", constraint.value


def validate(v, node, scope):
    layer = node.operands[0]
    if isinstance(layer, ast.NumberLiteral) and not valid_layer_literal(layer):
        v.error("semantic.width.layer_number", "Original layer number must be an integer from 0 to 1048575", layer)
    elif layer_lookup(v, scope)(layer) in {"edge", "error"}:
        v.error("semantic.width.layer_kind", node.op + " requires an original or derived polygon layer", layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    check_measurement_bounds(v, node.constraints, lookup, "semantic.width.bound",
                             "Width constraints must be nonnegative and cannot be < 0", "semantic.width.interval", width=True)
