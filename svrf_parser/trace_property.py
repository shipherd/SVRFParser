"""Device comparison statements; bracketed computation text is not SVRF geometry."""

from . import ast
from .tokens import TokenType as T

OPTIONS = frozenset({"ABSOLUTE", "STRING", "NO", "CELL", "SCALE", "UNITS"})
_POSITIONAL = ("SOURCE", "LAYOUT", "TOLERANCE1", "TOLERANCE2")


def extent(seg, i):
    first = True
    bracket = paren = 0
    opening = None
    completed = False
    while True:
        j = seg.next_non_newline_index(i)
        t = seg._token_at(j)
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} and not bracket:
            return j
        if t.type == T.EOF:
            return j
        next_trace = (t.type == T.IDENT and t.value == "TRACE" and
                      seg._token_at(j+1).type == T.IDENT and seg._token_at(j+1).value == "PROPERTY")
        if next_trace:
            close = seg.closing_bracket(opening) if bracket else None
            if close is None:
                return j
            i, bracket, first, completed = close + 1, 0, False, True
            continue
        if not bracket and (not paren or j != i):
            option = t.type == T.IDENT and t.value in OPTIONS
            if (completed and j != i and not option and t.type == T.IDENT and
                    t.value in seg.config.expression_prefix_words and seg._token_at(i-1).value != "LIST"):
                return j
            if not paren and t.type == T.SYMBOL and t.raw in {")", "]", "}", "{"}:
                return j
            if not option and (not first or j != i) and (
                    seg.starts_same_line_statement_at(j, "top") or
                    j != i and (seg.starts_line_statement_at(j) or seg.starts_operation_at(j) or
                                seg.starts_infix_line(j))):
                return j
        if t.type == T.SYMBOL:
            if t.raw == "[":
                if not bracket:
                    opening = j
                bracket += 1
            elif bracket:
                bracket -= t.raw == "]"
                completed |= not bracket
            elif t.raw == "(":
                paren += 1
            elif t.raw == ")":
                paren -= 1
        i, first = j + 1, False


def parse(p, end):
    def peek():
        return p._next_non_newline_index()

    def symbol(word):
        i = peek()
        return i < end and p.tokens[i].type == T.SYMBOL and p.tokens[i].raw == word

    def atom(numeric=False):
        i = peek()
        if i >= end:
            p._field_error("Expected TRACE PROPERTY value", i)
        p.pos = i + 1
        t = p.tokens[i]
        if t.type == T.IDENT:
            n = ast.VarRef(t.raw) if numeric else ast.TraceName(t.raw)
        elif t.type == T.STRING:
            n = ast.StringLiteral(t.value)
        elif t.type == T.NUMBER:
            n = ast.NumberLiteral(t.value)
        elif numeric and t.raw in {"+", "-"} and peek() < end and p.tokens[peek()].type == T.NUMBER:
            p.pos = peek() + 1
            x = p.tokens[p.pos-1].value
            n = ast.NumberLiteral(-x if t.raw == "-" else x)
        else:
            p._field_error("Expected TRACE PROPERTY name or value", i)
        return p._finish_node(n, i)

    def parameter():
        if not symbol("("):
            return None
        p.pos = peek() + 1
        n = atom()
        if not isinstance(n, (ast.TraceName, ast.StringLiteral)) or not symbol(")"):
            p._field_error("Expected one TRACE PROPERTY name in parentheses", peek())
        p.pos = peek() + 1
        return n

    def clause_value(numeric=False):
        i = peek()
        if i < end and p.tokens[i].type == T.IDENT and p.tokens[i].value in OPTIONS:
            p._field_error("Expected TRACE PROPERTY value", i)
        return atom(numeric)

    def word(s):
        i = peek()
        if i >= end or p.tokens[i].type != T.IDENT or p.tokens[i].value != s:
            p._field_error("Expected "+s+" in TRACE PROPERTY", i)
        p.pos = i+1

    i = peek()
    device = ""
    selector = None
    if i < end:
        element = atom()
        device = p.tokens[i].raw
        if device.upper() == "NO" and symbol("("):
            p._field_error("TRACE PROPERTY NO takes no arguments", peek())
        sub_index = p._next_non_newline_index(peek()+1) if symbol("(") else None
        sub = parameter()
        if sub is not None:
            device += "(" + p.tokens[sub_index].raw + ")"
        if device.upper() != "NO":
            selector = p._finish_node(ast.DeviceSelector(element, sub), i)
    args = []
    count = 0
    while (i := peek()) < end:
        t = p.tokens[i]
        value = param = None
        if symbol("["):
            kind = "COMPUTATION"
            j, depth = i+1, 1
            while j < end and depth:
                if p.tokens[j].type == T.SYMBOL:
                    depth += (p.tokens[j].raw == "[") - (p.tokens[j].raw == "]")
                j += 1
            if depth:
                p._field_error("Unclosed TRACE PROPERTY computation", i)
            if p._next_non_newline_index(i+1) == j-1:
                p._field_error("Expected a TRACE PROPERTY computation inside brackets", i)
            p.pos = j
            value = p._slice(t.offset, p.tokens[j-1].end_offset)
            if value is None:
                value = " ".join(tok.raw for tok in p.tokens[i:j])
        elif t.type == T.IDENT and t.value in OPTIONS:
            p.pos = i+1
            kind = t.value
            if kind in {"NO", "CELL"}:
                if kind == "NO":
                    word("CELL")
                word("LIST")
                kind = "NO CELL LIST" if kind == "NO" else "CELL LIST"
                value = clause_value()
            elif kind in {"SCALE", "UNITS"}:
                value = clause_value(kind == "SCALE")
        else:
            kind = _POSITIONAL[count] if count < len(_POSITIONAL) else "EXTRA"
            value = atom(count >= 2)
            param = parameter()
            count += 1
        args.append(p._finish_node(ast.TraceField(kind, value, param), i))
    return ast.TraceProperty(device, args, selector)


def validate(v, n):
    def error(code, msg, site):
        v.error("semantic.trace_property."+code, msg, site)

    if not n.device:
        error("missing_device", "TRACE PROPERTY requires a device", n)
        return
    if n.selector and isinstance(n.selector.component_type, ast.NumberLiteral):
        error("name", "Expected a TRACE PROPERTY name", n.selector.component_type)
    if n.device.upper() == "NO":
        if n.args:
            error("disabled_args", "TRACE PROPERTY NO takes no arguments", n.args[0])
        return
    if not n.args:
        error("missing_args", "TRACE PROPERTY requires both properties or a computation", n)
        return
    found = {}
    computation = any(isinstance(f, ast.TraceField) and f.kind == "COMPUTATION" for f in n.args)
    names = (ast.TraceName, ast.StringLiteral)
    ranks = {"SOURCE":0, "LAYOUT":1, "TOLERANCE1":2, "TOLERANCE2":3, "ABSOLUTE":4, "STRING":4,
             "COMPUTATION":0, "CELL LIST":5, "NO CELL LIST":5, "SCALE":6, "UNITS":7}
    rank = -1
    for f in n.args:
        if not isinstance(f, ast.TraceField):
            continue
        k, a = f.kind, f.value
        if k in found or k in {"CELL LIST", "NO CELL LIST"} and {"CELL LIST", "NO CELL LIST"} & found.keys():
            error("duplicate", "Repeated TRACE PROPERTY field", f)
        found[k] = f
        if k == "EXTRA":
            error("extra", "Unexpected TRACE PROPERTY argument", f)
        elif ranks[k] < rank:
            error("order", "TRACE PROPERTY field is out of order", f)
        else:
            rank = ranks[k]
        if computation and k not in {"COMPUTATION", "CELL LIST"}:
            error("computation_option", "Only CELL LIST may follow a trace computation", f)
        if k in {"SOURCE", "LAYOUT", "CELL LIST", "NO CELL LIST"} and not isinstance(a, names):
            error("name", "Expected a TRACE PROPERTY name", a)
        if k in {"TOLERANCE1", "TOLERANCE2", "SCALE"}:
            if not isinstance(a, (ast.NumberLiteral, ast.VarRef)) or isinstance(a, ast.NumberLiteral) and (
                    a.value < 0 or k == "SCALE" and a.value == 0):
                error("number", "Expected a nonnegative tolerance or a positive scale factor", a)
        if k == "UNITS" and not isinstance(a, ast.StringLiteral):
            error("units", "UNITS requires a quoted label", a)
    tol = "TOLERANCE1" in found
    if not computation and "LAYOUT" not in found:
        error("missing_args", "TRACE PROPERTY needs both source and layout properties", n)
    if "ABSOLUTE" in found and not tol:
        error("absolute", "ABSOLUTE requires a tolerance", found["ABSOLUTE"])
    if "STRING" in found and (tol or any(found[k].parameter for k in ("SOURCE", "LAYOUT") if k in found)):
        error("string", "STRING excludes tolerance and SPICE parameters", found["STRING"])
    if "NO CELL LIST" in found and tol:
        error("no_cell", "NO CELL LIST excludes tolerances", found["NO CELL LIST"])
    if ("SCALE" in found) != ("UNITS" in found):
        error("scale_units", "SCALE and UNITS must occur together", found.get("SCALE") or found["UNITS"])
