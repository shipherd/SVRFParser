"""Field ownership for DENSITY grid and output clauses."""

from sys import float_info

from . import ast
from .scalar_values import constant_number
from .tokens import TokenType as TT


FIELDS = frozenset({"WINDOW", "STEP", "PRINT", "RDB"})
_OPTIONS = FIELDS | {"TRUNCATE", "BACKUP", "IGNORE", "WRAP", "INSIDE", "INTERSECTING", "BY",
                      "CENTERED", "GRADIENT", "MAGNITUDE", "RELATIVE", "ABSOLUTE", "CORNER",
                      "CENTERS", "MAG", "MAXIMUM", "COMBINE"}


def parse_field(p):
    start = p.pos
    kind = p._advance().value
    if kind in {"PRINT", "RDB"}:
        only = p._take_field_token(TT.IDENT, "ONLY")
        filename = p._literal_field(path=True)
        if filename is None:
            p._field_error(f"DENSITY {kind} requires a filename")
        return p._finish_node(ast.DensityReport(kind, only, filename), start)

    values = []
    for _ in range(2):
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if (not (t.type in {TT.NUMBER, TT.IDENT, TT.STRING} or
                 t.type == TT.SYMBOL and t.value in {"(", "$", "+", "-"})
                or t.type == TT.IDENT and (t.value in _OPTIONS or p._field_definition(i)
                                          or p._field_starts_statement(i))):
            break
        p.pos = i
        values.append(p._parse_expression(35, context="scalar"))
    if not values:
        p._field_error(f"DENSITY {kind} requires a dimension")
    return p._finish_node(ast.DensityDimensions(kind, values), start)


def validate_fields(validator, node, family="density"):
    grids, reports = {}, {}
    for m in node.modifiers:
        if isinstance(m, ast.DensityReport):
            other = reports.get("PRINT" if m.kind == "RDB" else "RDB")
            if other and (other.only or m.only):
                validator.error("semantic.density.output", "PRINT and RDB cannot be combined with ONLY", m)
            reports[m.kind] = m
        elif isinstance(m, ast.DensityDimensions):
            values = [constant_number(v) for v in m.values]
            for arg, value in zip(m.values, values):
                if value is not None and value <= 0:
                    validator.error(f"semantic.{family}.dimension", f"{m.kind} dimensions must be positive", arg)
            grids[m.kind] = m, values
    if "STEP" not in grids:
        return
    step, steps = grids["STEP"]
    if "WINDOW" not in grids:
        validator.error(f"semantic.{family}.window", "STEP requires WINDOW", step)
        return
    windows = grids["WINDOW"][1]
    flagged = set()
    for axis in range(2):
        ix = min(axis, len(steps)-1)
        w, s = windows[min(axis, len(windows)-1)], steps[ix]
        if w is None or s is None or w <= 0 or s <= 0 or ix in flagged:
            continue
        q = w/s
        if q < 2**52:
            nearest = round(q)
            if nearest < 1 or abs(q-nearest) > 8*float_info.epsilon*max(q, 1):
                validator.error(f"semantic.{family}.step", "STEP must evenly divide WINDOW on each axis", step.values[ix])
                flagged.add(ix)
