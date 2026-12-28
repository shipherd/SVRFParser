"""Arithmetic shared by DENSITY and NET AREA RATIO, distinct from layer math."""

from . import ast
from .tokens import TokenType as T

_PRECEDENCE = {"+": 1, "-": 1, "||": 1, "&&": 1, "*": 2, "/": 2, "^": 2}
GEOMETRY = {"AREA", "PERIMETER", "COUNT", "VALUE"}
MATH = {"SQRT", "EXP", "LOG", "SIN", "COS", "TAN", "MIN", "MAX"}


def brackets(p, start, *, allow_empty=False):
    p.pos = start+1
    items = []
    if not (allow_empty and p._take_field_token(T.SYMBOL, "]")):
        items.append(parse_value(p))
        if not p._take_field_token(T.SYMBOL, "]"):
            p._field_error("Expected ] after measurement formula")
    return p._finish_node(ast.BracketExpr(items), start)


def parse_value(p, minimum=0, depth=0):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if depth > 128:
        p._field_error("Measurement formula nesting limit exceeded", i)
    if p._field_definition(i):
        p._field_error("Expected a measurement formula value", i)
    p.pos = i+1
    if t.type == T.NUMBER:
        left = ast.NumberLiteral(t.value)
    elif t.type in (T.IDENT, T.STRING) or t.raw == "$":
        if t.raw == "$":
            left = ast.LayerRef("$" + p._parse_name())
        else:
            p.pos = i
            name = p._parse_name()
            quoted = t.type == T.STRING and p.pos == i+1
            left = ast.StringLiteral(name) if quoted else ast.LayerRef(name)
            if not quoted and p._take_field_token(T.SYMBOL, "("):
                args = []
                if not p._take_field_token(T.SYMBOL, ")"):
                    while True:
                        args.append(parse_value(p, depth=depth+1))
                        if not p._take_field_token(T.SYMBOL, ","):
                            break
                    if not p._take_field_token(T.SYMBOL, ")"):
                        p._field_error("Expected ) in measurement formula")
                left = ast.FuncCall(name, args)
    elif t.raw in {"+", "-", "!", "~"}:
        left = ast.UnaryOp(t.raw, parse_value(p, 3, depth+1))
    elif t.raw == "(":
        left = parse_value(p, depth=depth+1)
        if not p._take_field_token(T.SYMBOL, ")"):
            p._field_error("Expected ) in measurement formula")
    else:
        p.pos = i
        p._field_error("Expected a measurement formula value", i)
    p._finish_node(left, i)
    while True:
        j = p._next_non_newline_index()
        op = p.tokens[j].raw
        bp = _PRECEDENCE.get(op, -1)
        if bp < minimum:
            return left
        p.pos = j+1
        right = parse_value(p, bp+1, depth+1)
        left = p._finish_node(ast.BinaryOp(op, left, right), i)


def formula_fields(value):
    if isinstance(value, ast.BracketExpr):
        return [(v, "measurement_value") for v in value.items]
    if isinstance(value, ast.FuncCall):
        return [(v, "layer" if value.name in GEOMETRY else "measurement_value") for v in value.args]
    if isinstance(value, ast.UnaryOp):
        return [(value.operand, "measurement_value")]
    if isinstance(value, ast.BinaryOp):
        return [(value.left, "measurement_value"), (value.right, "measurement_value")]
    return None
