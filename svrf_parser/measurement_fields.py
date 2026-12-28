"""Fields with guarded lookahead shared by geometric measurements."""

from . import ast
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .numeric_expression import constant_number, integral_operand, literal_decimal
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


def next_field_infix(p, i, keys=()):
    """Leave the left operand of a following operation out of an open name list."""
    if p.tokens[i].type not in {T.IDENT, T.STRING, T.NUMBER}:
        return False
    end = atom_end(p, i)
    seg = p._segmenter
    if (end is None or p.tokens[end].type != T.IDENT or
            p.tokens[end].value not in seg.config.infix_words and p.tokens[end].value != "NOT" or
            p.tokens[end].value in keys or p.tokens[end+1].raw in {":", "::"}):
        return False
    rhs = p._next_non_newline_index(end+1)
    return seg.can_start_expression_token(p.tokens[rhs]) and not (head(p, rhs, keys) or p._field_definition(rhs))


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


def _bad_layer_field(p, command, i):
    p.pos = i
    try:
        p._field_error("Expected a layer name in " + command, i)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def named_layers(p, command, *, keys=()):
    layers = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        # Definition lookahead otherwise joins a dangling qualifier to the
        # next line's assignment or rule name.
        end = i + 1
        while t.type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _bad_layer_field(p, command, end)
            end += 2
        if p._field_definition(i) or next_field_infix(p, i, keys):
            break
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "A layer name in " + command)
        if t.type == T.NUMBER or t.type == T.SYMBOL and t.raw != "}":
            _bad_layer_field(p, command, i)
        if t.type not in {T.IDENT, T.STRING}:
            break
        if (t.type == T.IDENT and end == i + 1
                and (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)):
            break
        p.pos = end
        if end > i + 1:
            name = name_from_span(p.tokens, i, end)
            layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
        else:
            layer = ast.StringLiteral(t.value) if t.type == T.STRING else ast.LayerRef(t.raw.upper())
        layers.append(p._finish_node(layer, i))
    if not layers:
        keep_infix_line(p, i, command, "a layer name")
        p._field_error(command + " requires a layer name", i)
    return layers


def guard_count(p, keys, label):
    """Keep dangling signs with the count, not the following statement."""
    end = p.pos
    i = p._next_non_newline_index(end)
    while p.tokens[i].raw in {"+", "-"}:
        end = i+1
        i = p._next_non_newline_index(end)
    t = p.tokens[i]
    if (p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)
            or i != end and next_field_infix(p, i, keys)):
        raise ParseError(label + " requires a numeric value", t.line, t.col, t,
                         recovery_end=end, recovery_limit=i)


def _guard_numeric_group(p, i):
    while p.tokens[i].raw in {"+", "-", "!", "~"}:
        i = p._next_non_newline_index(i+1)
    if p.tokens[i].raw != "(" or atom_end(p, i) is not None:
        return
    # An unmatched group must not absorb the next line's directive.
    j = i + 1
    while p.tokens[j].type not in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}:
        if p.tokens[j].raw in {"{", "}"}:
            return
        j += 1
    if p.tokens[j].type == T.NEWLINE:
        end = p._next_non_newline_index(j)
        if p._field_definition(end) or p._field_starts_statement(end):
            t = p.tokens[i]
            raise ParseError("Unclosed numeric group", t.line, t.col, t, recovery_end=end, recovery_limit=end)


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
    if numeric:
        _guard_numeric_group(p, i)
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
        inexact = integer and not integral_operand(c.value, lookup)
        if len(first) < 2:
            first.append(None if inexact else x)
        if inexact:
            v.error(range_code, message, c)
        elif x is None:
            continue
        elif x < 0 or x == 0 and c.op == "<" or integer and not x.is_integer():
            v.error(range_code, message, c)
        elif open_upper and x == 0 and c.op == ">=":
            v.error("semantic.width.lower_bound", "A >= a < b width interval cannot start at zero", c)
    if integer:
        check_count_interval(v, constraints, interval_code, first)
    else:
        check_interval(v, constraints, interval_code, values=first)


def check_count_interval(v, constraints, code, values):
    # Only literal endpoints can break a tie introduced by scalar rounding.
    if len(values) == 2 and values[0] == values[1] and values[0] is not None and values[0] >= 2**53:
        exact = [literal_decimal(c.value) for c in constraints[:2]]
        if None not in exact:
            values = exact
    check_interval(v, constraints, code, values=values)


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
    from .pattern_measure import LAYER_FIELDS
    if option.kind in LAYER_FIELDS:
        return "layer"
    if option.kind in {"LAYER_HOTSPOT", "LAYER_PATTERN_MASK", "LAYER_MASK", "LAYER_REGION", "PRESERVE", "UNMERGED"}:
        return "layer"
    if option.kind == "LAYER_TARGET":
        return "layer" if index == 0 else "scalar"
    if option.kind == "LAYER_CGLOBAL":
        return "layer" if index == 1 else "scalar"
    if option.kind == "LAYER_PATTERN_MARKER":
        return "literal" if index == len(option.arguments)-1 else "layer"
    if option.kind in {"OUTFILE", "REFERENCE_LIB", "OUTREF_ALL", "OUTFILE_NEW", "OUTFILE_COMMON", "LAYER_EMPTY",
                       "PATTERN_KEY", "PATTERN_NAME_PREFIX", "WINDOW_MARKER"} or (
            option.kind == "PATTERN_ATTR" and option.arguments and isinstance(option.arguments[index], ast.StringLiteral)):
        return "literal"
    if option.kind in {"COLOR", "TEXTTAG"} or (option.kind == "COMPRESS" and
            option.arguments and isinstance(option.arguments[0], ast.StringLiteral)):
        return "literal"
    if option.kind in {"EXTENDABLE", "EXTEND_REGION", "BLOCKER", "REFERENCE", "CLUSTER"}:
        return "layer"
    if option.kind in {"BY LAYER", "BLOCKOUT", "EXCLUDE FAULTS BETWEEN", "PORTSLAYER", "GROUPED BY"}:
        return "layer"
    if option.kind in {"RESULT NETS", "CELL"}:
        return "literal"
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
