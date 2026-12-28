"""Coordinate transforms, snap grids and text-marker expansion."""

from . import ast
from .database_units import off_database_grid
from .exceptions import ParseError
from .measurement_fields import argument as _argument, atom_end, head as _head, phrase as _phrase, resume_before_field
from .numeric_expression import constant_number, integral_operand
from .offgrid import layer_lookup
from .scalar_values import scoped_lookup
from .semantic_original_layers import validate_original_operand
from .tokens import TokenType as T

OPS = frozenset({"SHIFT", "SNAP", "ROTATE", "MAGNIFY", "DEANGLE", "EXPAND TEXT"})
_BY = {"BY"}
_MODE = {"ALL", "SKEW", "ORTHOGONAL", "ONLY"}
_TEXT = {"PRIMARY", "CASE", "BY"}


def shift(p, loc):
    by = ("BY",)
    layer = _argument(p, by, "SHIFT", "a layer", layer=True)
    i = p._next_non_newline_index()
    if not _head(p, i, by):
        p._field_error("SHIFT requires BY", i)
    p.pos = i+1
    axes = []
    for label in ("an x offset", "a y offset"):
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "-":
            p._field_error("Negative SHIFT offsets require parentheses", j)
        axes.append(_argument(p, by, "SHIFT BY", label, numeric=True))
    option = p._finish_node(ast.GeometryOption("BY", axes), i)
    return ast.DRCOp("SHIFT", [layer], [], [option], **loc)


def _expand_text(p, loc):
    op = "EXPAND TEXT"
    for count in (2, 1):
        resume_before_field(p, count, _BY)
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (_head(p, i, _BY) or p._field_definition(i) or
            (t.type not in {T.IDENT, T.NUMBER, T.STRING} and t.raw not in {"?", "$"}) or
            i != p.pos and (p._segmenter.starts_infix_line(i) or p._field_starts_statement(i))):
        p._field_error(op+" requires a text name or pattern", i)
    p.pos = i
    inputs = [p._parse_text_filter(set(), True)]
    if not _head(p, p._next_non_newline_index(), _BY):
        resume_before_field(p, 1, _BY)
        signed = p.tokens[p._next_non_newline_index()].raw in {"+", "-"}
        inputs.append(_argument(p, _BY, op, "an original text layer or BY", layer=not signed, bp=50, keep_next=True))
    _phrase(p, ("BY",), op)
    size = _argument(p, _TEXT, op+" BY", "a marker size", numeric=True, keep_next=True)
    modifiers = [("BY", size)]
    order = 0
    while _head(p, i := p._next_non_newline_index(), {"PRIMARY", "CASE"}):
        key = p.tokens[i].value
        rank, second = (1, "ONLY") if key == "PRIMARY" else (2, "SENSITIVE")
        if order >= rank:
            p._field_error("Repeated or out-of-order "+key+" option after "+op, i)
        p.pos = i+1
        _phrase(p, (second,), key)
        modifiers.append(key+" "+second)
        order = rank
    return ast.DRCOp(op, inputs, [], modifiers, **loc)


def _snap_grid(p, *, optional=False):
    # A dangling sign can make the expression parser take the next directive
    # as its operand. Look ahead without separating subtraction into two grids.
    start = i = p._next_non_newline_index()
    while True:
        while p.tokens[i].raw in {"+", "-"}:
            i = p._next_non_newline_index(i+1)
        t = p.tokens[i]
        if t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}:
            if i == start and optional and p._field_starts_statement(i):
                return None
            directive = t.value == "SNAP" and _head(p, p._next_non_newline_index(i+1), {"OFFGRID"})
            if directive or i != start and p.tokens[i-1].type == T.NEWLINE and p._starts_line_statement_at(i):
                raise ParseError("SNAP requires a grid", t.line, t.col, t, recovery_end=i, recovery_limit=i)
        end = atom_end(p, i)
        if end is None:
            if t.raw == "(":
                p.pos = i
                p._field_error("Expected ) after SNAP grid", i)
            break
        i = p._next_non_newline_index(end)
        if p.tokens[i].raw not in {"+", "-"}:
            break
    return _argument(p, _BY, "SNAP", "a y grid" if optional else "a grid",
                     optional=optional, numeric=True, keep_next=True)


def parse(p, op, loc):
    if op == "SHIFT":
        return shift(p, loc)
    if op == "EXPAND TEXT":
        return _expand_text(p, loc)
    if op in {"ROTATE", "MAGNIFY"}:
        resume_before_field(p, 1, _BY)
    layer = _argument(p, _BY, op, "an input layer", layer=True)
    if op in {"ROTATE", "MAGNIFY"}:
        _phrase(p, ("BY",), op)
        label = "an angle" if op == "ROTATE" else "a magnification factor"
        value = _argument(p, _BY, op+" BY", label, numeric=True, keep_next=True)
        return ast.DRCOp(op, [layer], [], [("BY", value)], **loc)
    if op == "DEANGLE":
        dev = _argument(p, _MODE, op, "a maximum deviation", numeric=True, keep_next=True)
        options = []
        if _head(p, i := p._next_non_newline_index(), {"SKEW", "ALL"}):
            options.append(p.tokens[i].value)
            p.pos = i+1
            if options == ["SKEW"] and _head(p, j := p._next_non_newline_index(), {"ORTHOGONAL"}):
                p.pos = j+1
                _phrase(p, ("ONLY",), "SKEW ORTHOGONAL")
                options.extend(("ORTHOGONAL", "ONLY"))
        if _head(p, i := p._next_non_newline_index(), _MODE):
            p._field_error("DEANGLE accepts only one edge mode", i)
        return ast.DRCOp(op, [layer, dev], [], options, **loc)
    grid = _snap_grid(p)
    y = _snap_grid(p, optional=True)
    return ast.DRCOp(op, [layer, grid] if y is None else [layer, grid, y], **loc)


def fact_fields(op):
    if op.op == "EXPAND TEXT":
        if len(op.operands) == 2:
            yield "layer", op.operands[1]
    else:
        yield "layer", op.operands[0]
    if op.op == "SHIFT":
        values = op.modifiers[0].arguments
    elif op.op in {"ROTATE", "MAGNIFY", "EXPAND TEXT"}:
        values = [op.modifiers[0][1]]
    else:
        values = op.operands[1:]
    for value in values:
        yield "scalar", value


def validate(v, op, scope):
    guards = v.symbol_table.guards
    lookup = scoped_lookup(v.scalar_values, scope, guards)
    for role, field in fact_fields(op):
        if role == "layer":
            if op.op == "EXPAND TEXT":
                validate_original_operand(v, field, scope, op.op, "semantic.expand_text.")
                continue
            kind = layer_lookup(v, scope)(field)
            if kind == "error" or kind == "edge" and op.op != "ROTATE":
                allowed = "a polygon or edge" if op.op == "ROTATE" else "a polygon"
                v.error("semantic.transform.layer_kind", f"{op.op} requires {allowed} layer", field)
        else:
            x = constant_number(field, lookup=lookup, on_error=v.error, require_finite=op.op == "SNAP")
            if x is None:
                continue
            if op.op == "SNAP" and (x <= 0 or not x.is_integer() or not integral_operand(field, lookup)):
                v.error("semantic.drc.geometry_value", "SNAP grid must be a positive integer", field)
            elif op.op in {"DEANGLE", "MAGNIFY", "EXPAND TEXT"}:
                if x <= 0:
                    v.error("semantic.drc.geometry_value", op.op+" requires a positive value", field)
                elif op.op == "DEANGLE" and v.database_units and off_database_grid(x, v.database_units.at(guards.resolve(scope.branch_path))):
                    v.error("semantic.deangle.precision", "Maximum deviation must be integral in database units", field)


def check_transform_tail(p, op):
    # In a higher-binding operand, the next value can belong to its caller.
    i = p.pos
    t = p.tokens[i]
    if p.tokens[i-1].type == T.NEWLINE or p._field_definition(i):
        return
    if (t.type in {T.NUMBER, T.STRING} or t.raw in {"(", "$"}
            or t.type == T.IDENT and (t.value == "BY" or t.value not in p._segmenter.config.infix_words
                                      and not p._field_starts_statement(i))):
        message = "SHIFT BY accepts exactly two offsets" if op == "SHIFT" else "Unexpected extra value after "+op
        if op == "SNAP":
            end = atom_end(p, i)
            if end is not None and p._field_starts_statement(end):
                raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)
        p._field_error(message, i)
