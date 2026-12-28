"""DFM growth arguments, spacing/width rows and their operation-level report."""

from . import ast, directive_scalars
from .conditional_fields import OPENERS, field_choice
from .measurement_fields import argument, bounds, head, keep_infix_line, phrase
from .numeric_expression import integral_operand
from .offgrid import layer_lookup
from .preprocessor_guards import GuardIndex, compatible, coverage, guarded_fields
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

_GROW = ("TARGETAREA", "MINWIDTH", "SPACE", "STEP", "ITERATIONS")
_ROWS = {"SPACE", "WIDTH"}
_DETAIL = {"WIDTH1", "WIDTH2", "OPPOSITE", "SQUARE", "PROJECTING", "EXCLUDE"}
_REPORT = {"MAXIMUM", "NOEMPTY", "WINDOW", "STEP", "INSIDE", "BY", "NOPSEUDO"}
_FIELDS = _ROWS | _DETAIL | _REPORT | {"REGION", "MEASURE", "RDB", "ONLY"}


def _option(p, kind, args, start):
    return p._finish_node(ast.GeometryOption(kind, args), start)


def grow(p, loc):
    op = "DFM GROW"
    layer = argument(p, _GROW, op, "a layer", layer=True)
    fields = []
    for key in _GROW:
        i = p._next_non_newline_index()
        if not head(p, i, (key,)):
            p._field_error(f"{op} requires {key}", i)
        p.pos = i+1
        j = p._next_non_newline_index()
        if key != "SPACE" and p.tokens[j].type == T.STRING and not p._field_definition(j):
            p.pos = j+1
            value = p._finish_node(ast.StringLiteral(p.tokens[j].value), j)
        else:
            value = argument(p, _GROW, op + " " + key, "a numeric value", numeric=True)
        fields.append(_option(p, key, [value], i))
    i = p._next_non_newline_index()
    if head(p, i, _GROW) and not keep_infix_line(p, i, op):
        directive_scalars.issue(p, i, "Repeated DFM GROW field")
    # A nested GROW may still be followed by another operand of its parent.
    start = p._expression_start
    if not start or p.tokens[start-1].type == T.NEWLINE or p.tokens[start-1].raw in {"=", "{"}:
        t = p.tokens[p.pos]
        if (t.type in {T.NUMBER, T.STRING} or t.raw in {"(", "$"} or
                t.type == T.IDENT and t.value not in p._segmenter.config.infix_words):
            if not directive_scalars.boundary(p, p.pos):
                directive_scalars.issue(p, p.pos, "Unexpected extra value after DFM GROW")
    return ast.DRCOp(op=op, operands=[layer], modifiers=fields, **loc)


def _required_bounds(p, key):
    result = bounds(p, _FIELDS, key, numeric=True)
    if not result:
        p._field_error(key + " requires a constraint")
    return result


def _group(kind):
    key = kind.split()[0]
    return "metric" if key in {"OPPOSITE", "SQUARE"} else key


def _options(p, keys, read, owns, repeat):
    out, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type == T.PREPROCESSOR and t.value in OPENERS:
            m = field_choice(p, i, lambda parser, j: read(parser, j, True) if head(parser, j, keys) else None, owns)
        elif head(p, i, keys):
            m = read(p, i, False)
            if m is not None:
                key = _group(m.kind)
                if key in seen:
                    p._field_error(repeat + key, i)
                seen.add(key)
        else:
            break
        if m is None:
            break
        out.append(m)
    return out


def _row_detail(p, j, row, op, guarded):
    key = p.tokens[j].value
    p.pos = j+1
    args = []
    if key in {"WIDTH1", "WIDTH2", "PROJECTING"}:
        if not guarded and key != "PROJECTING" and row != "SPACE":
            p._field_error(key + " requires a SPACE row", j)
        args = _required_bounds(p, key)
    elif key == "OPPOSITE" and p._take_field_token(T.IDENT, "EXTENDED"):
        key += " EXTENDED"
        args.append(argument(p, _FIELDS, key, "a distance", numeric=True))
    elif key == "EXCLUDE":
        if not guarded and (op != "TDDRC" or row != "SPACE"):
            p._field_error("EXCLUDE SHIELDED requires a TDDRC SPACE row", j)
        phrase(p, ("SHIELDED",), key)
        key += " SHIELDED"
        level = argument(p, _FIELDS, key, "a level", optional=True, numeric=True)
        if level is not None:
            args.append(level)
    return _option(p, key, args, j)


def _owns_detail(p, i):
    key = p.tokens[i].value
    after = p.tokens[p._next_non_newline_index(i+1)]
    if key in {"WIDTH1", "WIDTH2", "PROJECTING"}:
        return _comparison(after)
    return key != "EXCLUDE" or after.value == "SHIELDED"


def _row(p, i, op):
    row = p.tokens[i].value
    p.pos = i+1
    fields = _required_bounds(p, row)
    fields.extend(_options(p, _DETAIL, lambda parser, j, guarded: _row_detail(parser, j, row, op, guarded),
                           _owns_detail, "Repeated measurement row "))
    return _option(p, row, fields, i)


def _report_option(p, j, guarded):
    key = p.tokens[j].value
    after = p._next_non_newline_index(j+1)
    if key == "INSIDE" and not head(p, after, {"OF"}):
        return None
    p.pos = j+1
    values = []
    if key in {"WINDOW", "STEP"}:
        values.append(argument(p, _FIELDS, key, "a dimension", numeric=True))
        second = argument(p, _FIELDS, key, "a dimension", optional=True, numeric=True)
        if second is not None:
            values.append(second)
        return p._finish_node(ast.DensityDimensions(key, values), j)
    if key == "MAXIMUM":
        if p._take_field_token(T.IDENT, "ALL"):
            key += " ALL"
        else:
            values.append(argument(p, _FIELDS, key, "a value or ALL", numeric=True))
    elif key == "INSIDE":
        phrase(p, ("OF",), key)
        key += " OF"
        if p._take_field_token(T.IDENT, "EXTENT"):
            key += " EXTENT"
        elif p._take_field_token(T.IDENT, "LAYER"):
            key += " LAYER"
            values.append(argument(p, _FIELDS, key, "a layer", layer=True))
        else:
            values = [argument(p, _FIELDS, key, "four coordinates", numeric=True, bp=50) for _ in range(4)]
    elif key == "BY":
        phrase(p, ("CELL",), key)
        key += " CELL"
        if p._take_field_token(T.IDENT, "NOPSEUDO"):
            key += " NOPSEUDO"
    elif key == "NOPSEUDO":
        p._field_error("NOPSEUDO requires BY CELL", j)
    return _option(p, key, values, j)


def _report(p, i):
    only = p._take_field_token(T.IDENT, "ONLY")
    j = p._next_non_newline_index()
    dest = None if head(p, j, _FIELDS) else p._literal_field(path=True)
    if dest is None:
        p._field_error("Measurement RDB requires a filename", j)
    args = [p._finish_node(ast.StringLiteral(str(dest)), j)]
    args.extend(_options(p, _REPORT, _report_option,
                         lambda parser, j: parser.tokens[j].value != "BY" or
                         head(parser, parser._next_non_newline_index(j+1), {"CELL"}), "Repeated measurement RDB "))
    return _option(p, "RDB ONLY" if only else "RDB", args, i)


def _table_field(p, i, op):
    if head(p, i, _ROWS):
        return _row(p, i, op)
    if head(p, i, {"RDB"}):
        p.pos = i+1
        return _report(p, i)
    return None


def _comparison(t):
    return t.type == T.SYMBOL and t.value in {"<", "<=", ">", ">=", "==", "!="}


def _owns_error(p, i):
    # WIDTH followed by a layer may be an independent operation, not a table row.
    return head(p, i, {"RDB"}) or (head(p, i, _ROWS) and
            _comparison(p.tokens[p._next_non_newline_index(i+1)]))


def measurement_table(p, op, loc):
    i = p._next_non_newline_index()
    edge = p._take_field_token(T.SYMBOL, "[")
    layer = argument(p, _FIELDS, op, "a layer", layer=True)
    if edge:
        if not p._take_field_token(T.SYMBOL, "]"):
            p._field_error("Expected ] after measurement input layer")
        layer = p._finish_node(ast.BracketExpr([layer]), i)
    fields = []
    i = p._next_non_newline_index()
    if p._take_field_token(T.IDENT, "REGION"):
        fields.append(_option(p, "REGION", [], i))
    i = p._next_non_newline_index()
    if p._take_field_token(T.IDENT, "BY"):
        phrase(p, ("POLYGON",), "BY")
        fields.append(_option(p, "BY POLYGON", [], i))
        i = p._next_non_newline_index()
        if p._take_field_token(T.IDENT, "MEASURE"):
            phrase(p, ("ALL",), "MEASURE")
            fields.append(_option(p, "MEASURE ALL", [], i))
    started = direct_report = False
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type == T.PREPROCESSOR and t.value in OPENERS:
            field = field_choice(p, i, lambda parser, j: _table_field(parser, j, op), _owns_error)
        else:
            if not started and not head(p, i, _ROWS):
                break
            field = _table_field(p, i, op)
            if field is not None:
                if direct_report:
                    p._field_error("Measurement RDB must follow all rows", i)
                if field.kind.startswith("RDB"):
                    if op == "TDDRC":
                        p._field_error("TDDRC does not accept a measurement RDB", i)
                    direct_report = True
        if field is None:
            break
        fields.append(field)
        started = True
    if not started:
        p._field_error(op + " requires a SPACE or WIDTH row", i)
    if (head(p, i, {"REGION", "MEASURE"}) or head(p, i, {"BY"})
            and head(p, p._next_non_newline_index(i+1), {"POLYGON"})):
        p._field_error("Measurement header options must precede all rows", i)
    return ast.DRCOp(op=op, operands=[layer], modifiers=fields, **loc)


def _choice_fields(items, guards, region):
    if any(isinstance(f, ast.IfDef) for f in items):
        return list(guarded_fields(items, guards, region)), True
    return [(f, region) for f in items], False


def _duplicate(v, f, r, seen, code):
    group = seen.setdefault(_group(f.kind), set())
    if any(compatible(other, r) for other in group):
        v.error(code, "Repeated option on a reachable branch", f)
    group.add(r)


def _validate_row(v, op, row, guards, region):
    fields, choices = _choice_fields(row.arguments, guards, region)
    seen = {}
    for f, r in fields:
        if not isinstance(f, ast.GeometryOption):
            continue
        if choices:
            _duplicate(v, f, r, seen, "semantic.measure.row_duplicate")
        if f.kind in {"WIDTH1", "WIDTH2"} and row.kind != "SPACE":
            v.error("semantic.measure.row_option", f.kind+" requires a SPACE row", f)
        if f.kind == "EXCLUDE SHIELDED":
            if op != "TDDRC" or row.kind != "SPACE":
                v.error("semantic.measure.row_option", "EXCLUDE SHIELDED requires a TDDRC SPACE row", f)
            if f.arguments:
                level = f.arguments[0]
                x = constant_number(level)
                if x is not None and (x % 1 or not 0 <= x <= 4):
                    v.error("semantic.measure.shield", "Shielding level must be an integer from zero to four", level)


def _validate_report(v, report, guards, region):
    fields, choices = _choice_fields(report.arguments[1:], guards, region)
    windows = {r for f, r in fields if f.kind == "WINDOW"}
    grids = windows | {r for f, r in fields if f.kind == "STEP" or f.kind.startswith("INSIDE OF")}
    seen = {}
    for f, r in fields:
        if choices:
            _duplicate(v, f, r, seen, "semantic.measure.report_option")
        if f.kind == "MAXIMUM":
            value = f.arguments[0]
            x = constant_number(value)
            if x is not None and (x <= 0 or x % 1):
                v.error("semantic.measure.maximum", "RDB MAXIMUM must be ALL or a positive integer", value)
        elif f.kind == "STEP":
            level = coverage(windows, r) if choices else 2 if windows else 0
            if level == 0:
                v.error("semantic.measure.window", "RDB STEP requires WINDOW", f)
            elif level == 1:
                v.warning("semantic.measure.conditional_window", "RDB STEP has WINDOW on only some branches", f)
        elif f.kind.startswith("BY CELL") and (any(compatible(other, r) for other in grids) if choices else grids):
            v.error("semantic.measure.partition", "BY CELL cannot be combined with WINDOW or INSIDE OF", f)


def fact_fields(n):
    yield "layer", n.operands[0]
    for m in n.modifiers:
        if not isinstance(m.arguments[0], ast.StringLiteral):
            yield "scalar", m.arguments[0]


def validate_grow(v, n, scope):
    layer = n.operands[0]
    if layer_lookup(v, scope)(layer) in {"edge", "error"}:
        v.error("semantic.grow.layer_kind", "DFM GROW requires a polygon layer", layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for m in n.modifiers:
        value = m.arguments[0]
        if isinstance(value, ast.StringLiteral):
            if not value.value:
                v.error("semantic.grow.property", "Expected a nonempty growth property name", value)
            continue
        iterations = m.kind == "ITERATIONS"
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=iterations)
        if iterations and x is not None and (x <= 0 or not x.is_integer() or not integral_operand(value, lookup)):
            v.error("semantic.grow.iterations", "ITERATIONS must be a positive integer", value)


def validate_measurement(v, n, scope):
    choices = any(isinstance(m, ast.IfDef) for m in n.modifiers)
    guards = query = None
    if choices or any(isinstance(m, ast.GeometryOption) and any(isinstance(f, ast.IfDef) for f in m.arguments)
                      for m in n.modifiers):
        guards = v.symbol_table.guards or GuardIndex([n])
        query = guards.resolve(scope.branch_path)
        if query is None:
            return
    rows, reports = set(), set()
    fields = guarded_fields(n.modifiers, guards, query) if choices else ((m, query) for m in n.modifiers)
    for m, region in fields:
        if not isinstance(m, ast.GeometryOption):
            continue
        if m.kind == "REGION" and isinstance(n.operands[0], ast.BracketExpr):
            v.error("semantic.measure.region", "REGION and bracketed edge output are mutually exclusive", m)
        elif m.kind in _ROWS:
            if choices:
                rows.add(region)
                if any(compatible(r, region) for r in reports):
                    v.error("semantic.measure.row_order", "Measurement rows must precede the RDB", m)
            _validate_row(v, n.op, m, guards, region)
        elif m.kind in {"RDB", "RDB ONLY"}:
            if choices:
                if n.op == "TDDRC":
                    v.error("semantic.measure.report", "TDDRC does not accept a measurement RDB", m)
                elif any(compatible(r, region) for r in reports):
                    v.error("semantic.measure.report_count", "Only one measurement RDB is allowed per branch", m)
                reports.add(region)
            _validate_report(v, m, guards, region)
    if choices:
        level = coverage(rows, query)
        if level == 0:
            v.error("semantic.measure.rows", "No reachable SPACE or WIDTH row", n)
        elif level == 1:
            v.warning("semantic.measure.conditional_rows", "A measurement row is present on only some branches", n)
