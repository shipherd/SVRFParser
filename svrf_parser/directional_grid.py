"""Direction-specific grids with two layer operands and an ordered list of measurements."""

from . import ast
from .database_units import off_database_grid
from .conditional_fields import OPENERS, field_choice
from .exceptions import ParseError
from .measurement_fields import argument, head, phrase
from .preprocessor_guards import compatible, coverage, guarded_fields
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

OP = "OFFGRID DIRECTIONAL"
DIRECTIONS = frozenset({"LEFT", "RIGHT", "TOP", "BOTTOM"})
_FACING = {"FACE", "NOFACE"}
_FIELDS = DIRECTIONS | _FACING | {"EDGE"}
_STOPS = _FIELDS | {"INSIDE"}


def _row(p, i, guarded=False):
    if not head(p, i, _FIELDS) or (guarded or i != p.pos) and p._segmenter.starts_infix_line(i):
        return None
    kind = p.tokens[i].value
    if kind in _FACING:
        p._field_error(kind + " requires an immediately preceding direction pair", i)
    p.pos = i + 1
    args = []
    if kind in DIRECTIONS:
        args = [argument(p, _STOPS, kind, label, numeric=True) for label in ("an initial distance", "a step")]
        j = p._next_non_newline_index()
        if head(p, j, _FACING) and not (j != p.pos and p._segmenter.starts_infix_line(j)):
            p.pos = j + 1
            args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
    row = p._finish_node(ast.GeometryOption(kind, args), i)
    if guarded:
        from .offgrid import check_tail
        check_tail(p)
    return row


def read_fields(p):
    rows = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type == T.PREPROCESSOR and t.value in OPENERS:
            row = field_choice(p, i, lambda p, j: _row(p, j, True), lambda p, j: head(p, j, _FIELDS))
        else:
            row = _row(p, i)
        if row is None:
            return rows
        rows.append(row)


def parse(p, loc):
    layer = argument(p, _STOPS, OP, "an input layer", layer=True)
    phrase(p, ("INSIDE", "OF", "LAYER"), OP)
    mask = argument(p, _STOPS, OP, "an enclosing layer", layer=True)
    return ast.DRCOp(OP, [layer, mask], [], read_fields(p), **loc)


def header(body):
    if len(body) == 1:
        stmt = body[0]
        op = stmt.expression if isinstance(stmt, ast.LayerAssignment) else stmt
        if isinstance(op, ast.DRCOp) and op.op == OP:
            return op
    return None


def shared(p, control):
    i = p._next_non_newline_index()
    if (not (head(p, i, DIRECTIONS | {"EDGE"}) or p.tokens[i].type == T.PREPROCESSOR and p.tokens[i].value in OPENERS)
            or not header(control.then_body) or not header(control.else_body)):
        return control
    from .offgrid import check_tail
    try:
        rows = read_fields(p)
        if rows:
            check_tail(p)
    except ParseError as exc:
        # A malformed shared field belongs to this choice, not to the next statement.
        if exc.recovery_limit is not None:
            exc.recovery_end = exc.recovery_limit
        raise
    if not rows:
        return control
    return ast.GridDirectionChoice(rows=rows, expression_test=isinstance(control, ast.IfDefExp),
                                   name=control.name, value=control.value, negated=control.negated,
                                   then_body=control.then_body, else_body=control.else_body,
                                   line=control.line, col=control.col)


def scalar_fields(*groups):
    pending = [iter(rows) for rows in groups]
    while pending:
        f = next(pending[-1], None)
        if f is None:
            pending.pop()
        elif isinstance(f, ast.IfDef):
            pending.extend((iter(f.else_body), iter(f.then_body)))
        else:
            yield from f.arguments[:2]


def _record(seen, row, region):
    # A third row conflicts only if both earlier rows can coexist with it
    # and with each other. Mutually exclusive alternatives do not count twice.
    prior = seen.setdefault(row.kind, [])
    mode = row.arguments[2].kind if len(row.arguments) > 2 else None
    active = []
    for prev_mode, other in prior:
        if compatible(other, region):
            if prev_mode == mode or any(compatible(x, other) for x in active):
                conflict = True
                break
            active.append(other)
    else:
        conflict = False
    prior.append((mode, region))
    return conflict


def _rows(v, fields, seen, scope):
    guards = v.symbol_table.guards
    for f, region in fields:
        if _record(seen, f, region):
            v.error("semantic.directional_grid.duplicate", "Repeated or ambiguous directional grid field", f)
        lookup = scoped_lookup(v.scalar_values, scope, guards, query=region)
        for i, x in enumerate(f.arguments[:2]):
            value = constant_number(x, lookup=lookup, on_error=v.error)
            if value is None:
                continue
            if value < 0 or (not i and value == 0):
                v.error("semantic.directional_grid.distance", "Expected a positive initial distance or a nonnegative step", x)
            elif v.database_units and off_database_grid(value, v.database_units.at(region), x):
                v.error("semantic.directional_grid.precision", "Distance must be integral in database units", x)


def validate_choice(v, n, scope):
    guards = v.symbol_table.guards
    query = guards.resolve(scope.branch_path)
    if query is None:
        return
    seen = {}
    for side, arm in ((True, n.then_body), (False, n.else_body)):
        branch = guards.arm(query, id(n), side)
        if branch is not None:
            for row, region in guarded_fields(header(arm).modifiers, guards, branch):
                _record(seen, row, region)
    _rows(v, guarded_fields(n.rows, guards, query), seen, scope)
    for row in n.rows:
        v._validate_value(row, scope)


def validate(v, n, scope):
    from .offgrid import layer_lookup
    guards = v.symbol_table.guards
    query = guards.resolve(scope.branch_path)
    if query is None:
        return
    shared = v.expression_contexts.grid_shared.get(id(n), ()) if v.expression_contexts else ()
    lookup = layer_lookup(v, scope)
    for i, x in enumerate(n.operands[:2]):
        kind = lookup(x)
        if kind == "error" or i and kind == "edge":
            v.error("semantic.directional_grid.layer_kind",
                    "Expected an enclosing polygon layer" if i else "Expected polygon or edge input", x)
    fields = list(guarded_fields(n.modifiers, guards, query))
    directions = {r for f,r in fields if f.kind in DIRECTIONS}
    directions.update(r for f,r in guarded_fields(shared, guards, query) if f.kind in DIRECTIONS)
    level = coverage(directions, query)
    if not level:
        v.error("semantic.directional_grid.direction", "At least one directional grid measurement is required", n)
    elif level == 1:
        v.warning("semantic.directional_grid.conditional_direction", "A directional grid measurement is present on only some branches", n)
    _rows(v, fields, {}, scope)
