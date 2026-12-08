"""Fields with guarded lookahead shared by geometric measurements."""

from . import ast
from .exceptions import ParseError
from .scalar_values import constant_number
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

_CMP = PARSER_SPEC.table("comparison_symbols")
_FUNCTIONS = PARSER_SPEC.table("function_like_names")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def head(p, i, choices):
    t = p.tokens[i]
    return (t.type == T.IDENT and t.value in choices and p.tokens[i+1].raw not in {":", "::"}
            and not p._field_definition(i))


def atom_end(p, i):
    if p.tokens[i].raw == "$":
        i += 1
    end = p._segmenter._simple_input_end(i)
    # Name lookahead can cross a newline to find a namespace separator.
    # Keep a trailing physical boundary for callers deciding statement ownership.
    if end is not None:
        while end > i and p.tokens[end-1].type == T.NEWLINE:
            end -= 1
    return end


def scalar_end(p, i, reserved):
    """Look past a scalar without consuming it; only the Pratt parser builds its tree."""
    while True:
        while p.tokens[i].raw in {"+", "-", "!", "~"}:
            i = p._next_non_newline_index(i+1)
        if reserved(p, i) or p._field_definition(i):
            return None
        end = atom_end(p, i)
        if end is None:
            return None
        if (p.tokens[i].type == T.IDENT and p.tokens[end].raw == "(" and
                (p.tokens[end-1].end_offset == p.tokens[end].offset or p.tokens[i].value in _FUNCTIONS)):
            end = atom_end(p, end)
            if end is None:
                return None
        if p.tokens[end].raw not in _ARITHMETIC:
            return end
        i = p._next_non_newline_index(end+1)


def resume_before_field(p, count, heads):
    # A wrapped name can also start a statement. Claim it only when the
    # remaining names lead directly to an option of this operation.
    i = p._next_non_newline_index()
    if i == p.pos or not p._field_starts_statement(i):
        return
    j = i
    for _ in range(count):
        end = p._segmenter.scan_name_end(j)
        if end is None or p._field_definition(j):
            return
        j = p._next_non_newline_index(end)
    if head(p, j, heads):
        p.pos = i


def keep_infix_line(p, i, op, label=None):
    if i == p.pos or not p._segmenter.starts_infix_line(i):
        return False
    if label is not None:
        t = p.tokens[i]
        raise ParseError(f"{op} requires {label}", t.line, t.col, t, recovery_end=p.pos, recovery_limit=i)
    return True


def no_extra_value(p, op):
    t = p.tokens[p.pos]
    if (t.type in {T.NUMBER,T.STRING} or t.raw in {"(","$"}) and not p._field_definition(p.pos):
        p._field_error("Unexpected extra value after "+op, p.pos)


def no_extra_field(p, op):
    no_extra_value(p, op)
    i = p.pos
    t = p.tokens[i]
    if (t.type == T.IDENT and not p._field_definition(i) and t.value not in p._segmenter.config.infix_words
            and not p._field_starts_statement(i) and not p._segmenter.starts_infix_line(i)):
        p._field_error("Unexpected extra value after "+op, i)


def reject_bracket_field(p, op):
    """Recover a whole unwanted field, not an assignment from inside its brackets."""
    start = p.pos
    depth, first_line = 1, None
    i = start + 1
    while i < p.length:
        t = p.tokens[i]
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
            break
        if t.type == T.NEWLINE and first_line is None:
            first_line = i
        if t.raw == "[":
            depth += 1
        elif t.raw == "]":
            depth -= 1
            if not depth:
                i += 1
                break
        i += 1
    end = p._next_non_newline_index(first_line if depth and first_line is not None else i)
    t = p.tokens[start]
    raise ParseError(op+" takes no arguments", t.line, t.col, t, recovery_end=end, recovery_limit=end)


def recover_field_row(p, error):
    # Junk on this row isn't a new expression. The field's recovery limit
    # still protects the next definition or independent operation.
    i = error.recovery_end
    if i is not None and error.recovery_limit is not None:
        while i < error.recovery_limit and p.tokens[i].type != T.NEWLINE:
            i += 1
        error.recovery_end = i


def argument(p, heads, op, label, *, layer=False, optional=False, numeric=False, bp=None, keep_next=False):
    i = p._next_non_newline_index()
    if keep_next and keep_infix_line(p, i, op, None if optional else label):
        return None
    t = p.tokens[i]
    ok = (t.type in (T.IDENT, T.NUMBER) or not numeric and t.type == T.STRING
          or t.raw in ({"(", "$"} if layer else {"(", "$", "+", "-", "!", "~"}))
    if (not ok or head(p, i, heads) or p._field_definition(i) or
            (optional or i != p.pos) and t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and (p._field_starts_statement(i) or optional and t.value in p._segmenter.config.infix_words)):
        if optional:
            return None
        p._field_error(f"{op} requires {label}", i)
    p.pos = i
    value = p._parse_expression(bp if bp is not None else 50 if layer else 35, context="layer" if layer else "scalar")
    if numeric and isinstance(value, ast.StringLiteral):
        p._field_error("Expected a numeric measurement value", i)
    return value


def bound(p, i, heads, op, *, numeric=False, keep_next=False):
    p.pos = i+1
    val = argument(p, heads, op, "a constraint value", numeric=numeric, keep_next=keep_next)
    return p._finish_node(ast.Constraint(p.tokens[i].value, val), i)


def bounds(p, heads, op, *, numeric=False, keep_next=False):
    values = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type != T.SYMBOL or t.value not in _CMP:
            return values
        values.append(bound(p, i, heads, op, numeric=numeric, keep_next=keep_next))


def phrase(p, tail, label):
    for word in tail:
        if not p._take_field_token(T.IDENT, word):
            p._field_error(label + " requires " + word)


def window_coordinates(p, heads):
    values = []
    for _ in range(4):
        i = p._next_non_newline_index()
        if p.tokens[i].raw.startswith("-"):
            p._field_error("Enclose a negative window coordinate in parentheses", i)
        values.append(argument(p, heads, "INSIDE OF", "four coordinates", numeric=True, bp=50, keep_next=True))
    return values


def check_measurement_bounds(v, constraints, lookup, range_code, message, interval_code, *, integer=False, width=False):
    first = []
    open_upper = width and any(c.op == "<" for c in constraints)
    for c in constraints:
        x = constant_number(c.value, lookup=lookup, on_error=v.error)
        if len(first) < 2:
            first.append(x)
        if x is None:
            continue
        if x < 0 or x == 0 and c.op == "<" or integer and not x.is_integer():
            v.error(range_code, message, c)
        elif open_upper and x == 0 and c.op == ">=":
            v.error("semantic.width.lower_bound", "A >= a < b width interval cannot start at zero", c)
    check_interval(v, constraints, interval_code, values=first)


def check_interval(v, constraints, code, lookup=None, *, values=None):
    if len(constraints) < 2:
        return
    a, b = constraints[:2]
    low, high = (b, a) if a.op in {"<", "<="} else (a, b)
    if low.op not in {">", ">="} or high.op not in {"<", "<="}:
        v.error(code, "Expected one lower and one upper bound", b)
    else:
        if values is None:
            lo, hi = constant_number(low.value, lookup=lookup), constant_number(high.value, lookup=lookup)
        else:
            lo, hi = values if low is a else reversed(values)
        if lo is not None and hi is not None and (lo > hi or lo == hi and (low.op == ">" or high.op == "<")):
            v.error(code, "Empty constraint interval", b)
    if len(constraints) > 2:
        v.error(code, "An interval accepts at most two bounds", constraints[2])


def option_role(option, index=0):
    if option.kind == "INSIDE OF" and len(option.arguments) == 4:
        return "scalar"
    if option.kind == "PROPERTY" and index==1 and len(option.arguments)==3 and isinstance(option.arguments[0], ast.GeometryOption):
        return "scalar"
    if option.kind == "ANCHOR_EDGES" and index < 2 or option.kind == "BLOCK" and index == 1:
        return "layer"
    if option.kind in {"INSIDE OF", "OUTSIDE OF", "INSIDE OF LAYER", "ACCUMULATE", "OPENVIA", "EXCLUDE EDGE", "LOCATE", "IGNORE"}:
        return "layer"
    if (option.kind in {"RDB", "RDB ONLY", "PROPERTY", "COMMENT", "INSIDE OF CELL", "CELL LIST", "LIST",
                        "PRINT NETS", "PRINT POLYGONS", "POWERNAME", "GROUNDNAME", "LABELNAME", "BREAKNAME", "RESULT CELLS"} or option.kind in {"TARGETAREA", "MINWIDTH", "STEP", "ITERATIONS"}
            and option.arguments and isinstance(option.arguments[0], ast.StringLiteral)):
        return "literal"
    return "scalar"
