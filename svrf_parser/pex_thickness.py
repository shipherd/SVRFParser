"""PEX thickness: a deck-level layer and a separate, case-preserving equation language."""

from . import ast
from .exceptions import ParseError
from .tokens import TokenType as T


PRECEDENCE = {"||": 2, "&&": 3, "|": 4, "^": 5, "&": 6, "==": 7, "!=": 7,
              "<": 8, "<=": 8, ">": 8, ">=": 8, "<<": 9, ">>": 9,
              "+": 10, "-": 10, "*": 11, "/": 11, "%": 11}
_FORBIDDEN = {"WHILE", "DO", "FOR", "SWITCH"}


def _boundary(p, i):
    """Find the closing bracket, or an unmistakable enclosing deck boundary."""
    depth = braces = 0
    start = i
    while i < p.length:
        t = p.tokens[i]
        if t.type == T.EOF or t.type == T.PREPROCESSOR and t.value != "#INCLUDE":
            return i
        if t.type == T.SYMBOL:
            if t.value == "[":
                depth += 1
            elif t.value == "]":
                depth -= 1
                if not depth:
                    return i+1
            elif t.value == "{":
                braces += 1
            elif t.value == "}":
                if not braces:
                    return i
                braces -= 1
        if t.type == T.IDENT and i > start and p.tokens[i-1].type == T.NEWLINE:
            j = p._next_non_newline_index(i+1)
            if (t.raw.upper() not in {"ELSE", "IF", "DO", "WHILE", "FOR", "SWITCH"} and p.tokens[j].value == "{" or
                    t.value in {"LAYER", "PEX", "DMACRO"} and p.tokens[j].type == T.IDENT):
                return i
            if p.tokens[j].value == "=":
                rhs = p._next_non_newline_index(j+1)
                if (p.tokens[rhs].type == T.IDENT and p._segmenter.starts_operation_at(rhs)
                        and p.tokens[p._next_non_newline_index(rhs+1)].type in (T.IDENT, T.STRING)):
                    return i
        i += 1
    return p.length-1


class _Equation:
    def __init__(self, p, end):
        self.p, self.end = p, end

    def fail(self, message, i):
        t = self.p.tokens[i]
        limit = self.p._next_non_newline_index(self.end)
        raise ParseError(message, t.line, t.col, t, recovery_end=self.end, recovery_limit=limit)

    def peek(self):
        return self.p._next_non_newline_index()

    def take(self, word):
        i = self.peek()
        if i < self.end and self.p.tokens[i].raw.upper() == word:
            self.p.pos = i+1
            return True
        return False

    def expect(self, word):
        if not self.take(word):
            self.fail("Expected " + word, self.peek())

    def local(self):
        p, i = self.p, self.peek()
        if i >= self.end or p.tokens[i].type != T.IDENT:
            self.fail("Expected an equation name", i)
        p.pos = i+1
        return p._finish_node(ast.EquationName(p.tokens[i].raw), i)

    def expression(self, minimum=0, depth=0):
        p, a = self.p, self.peek()
        if depth > 128:
            self.fail("Equation nesting limit exceeded", a)
        t = p.tokens[a]
        if a >= self.end:
            self.fail("Expected an equation value", a)
        if t.type == T.NUMBER:
            p.pos = a+1
            lhs = p._finish_node(ast.NumberLiteral(t.value), a)
        elif t.type == T.IDENT and t.raw.upper() not in _FORBIDDEN and t.raw.upper() not in {"IF", "ELSE", "PROPERTY"}:
            lhs = self.local()
            name = lhs.name
            while self.take("::"):
                name += "::" + self.local().name
            if self.take("("):
                args = []
                if not self.take(")"):
                    args.append(self.expression(depth=depth+1))
                    while self.take(","):
                        args.append(self.expression(depth=depth+1))
                    self.expect(")")
                lhs = p._finish_node(ast.FuncCall(name, args), a)
            elif name != lhs.name:
                lhs = p._finish_node(ast.EquationName(name), a)
        elif self.take("("):
            lhs = self.expression(depth=depth+1)
            self.expect(")")
        elif t.type == T.SYMBOL and t.raw in {"+", "-", "!", "~", "&"}:
            p.pos = a+1
            lhs = p._finish_node(ast.UnaryOp(t.raw, self.expression(12, depth+1)), a)
        else:
            self.fail("Expected an equation value", a)
        while True:
            i = self.peek()
            op = p.tokens[i].raw
            if i >= self.end:
                return lhs
            if op == "?" and minimum <= 1:
                p.pos = i+1
                yes = self.expression(depth=depth+1)
                self.expect(":")
                no = self.expression(1, depth+1)
                pair = p._finish_node(ast.BinaryOp(":", yes, no), i+1)
                lhs = p._finish_node(ast.BinaryOp("?:", lhs, pair), a)
                continue
            bp = PRECEDENCE.get(op, -1)
            if bp < minimum:
                return lhs
            p.pos = i+1
            rhs = self.expression(bp+1, depth+1)
            lhs = p._finish_node(ast.BinaryOp(op, lhs, rhs), a)

    def arm(self, depth):
        if self.take("{"):
            return self.sequence("}", depth)
        row = self.statement(depth)
        self.take(";")
        return [row]

    def statement(self, depth):
        p, a = self.p, self.peek()
        if depth > 128:
            self.fail("Equation nesting limit exceeded", a)
        t = p.tokens[a]
        word = t.raw.upper() if t.type == T.IDENT else ""
        if word in _FORBIDDEN:
            self.fail("Unsupported control statement in thickness equation", a)
        if (t.value in {"INCLUDE", "#INCLUDE"} and (not a or p.tokens[a-1].type == T.NEWLINE)
                and p.tokens[a+1].raw not in {"=", "("}):
            j = a+1
            while j < self.end and p.tokens[j].type != T.NEWLINE and p.tokens[j].raw not in {"}", "]"}:
                j += 1
            ts = p.tokens[a+1:j]
            if not ts or any(x.end_offset != y.offset for x, y in zip(ts, ts[1:])):
                self.fail("INCLUDE requires one filename", a)
            p.pos = j
            path = "".join(x.value if x.type == T.STRING else x.raw for x in ts)
            return p._finish_node(ast.Include(path, preprocessor=t.value == "#INCLUDE"), a)
        if self.take("PROPERTY"):
            names = [self.local()]
            while self.take(","):
                names.append(self.local())
            return p._finish_node(ast.EquationProperty(names), a)
        if self.take("IF"):
            self.expect("(")
            cond = self.expression()
            self.expect(")")
            yes, elifs, no = self.arm(depth+1), [], []
            while self.take("ELSE"):
                if not self.take("IF"):
                    no = self.arm(depth+1)
                    break
                self.expect("(")
                test = self.expression()
                self.expect(")")
                elifs.append((test, self.arm(depth+1)))
            return p._finish_node(ast.IfExpr(cond, yes, elifs, no), a)
        if t.type == T.IDENT and p.tokens[p._next_non_newline_index(a+1)].raw == "=":
            target = self.local()
            self.expect("=")
            return p._finish_node(ast.EquationAssignment(target, self.expression()), a)
        return self.expression()

    def sequence(self, close, depth):
        rows = []
        while True:
            if self.take(close):
                return rows
            if self.peek() >= self.end:
                self.fail("Expected " + close, self.peek())
            if self.take(";"):
                continue
            rows.append(self.statement(depth))
            i = self.p.pos
            t = self.p.tokens[i]
            if (i < self.end and t.type != T.NEWLINE and t.raw not in {";", close}
                    and not (t.type == T.IDENT and (t.raw.upper() in {"IF", "PROPERTY"} or
                             self.p.tokens[self.p._next_non_newline_index(i+1)].raw == "="))):
                self.fail("Expected a separator after thickness equation statement", i)


def parse_thickness(p):
    a = p.pos
    i = p._next_non_newline_index(a+1)
    if (p.tokens[i].type != T.IDENT or p.tokens[i].value != "THICKNESS" or p._field_definition(i)
            or p.tokens[i+1].raw in {":", "::"}):
        return None
    p.pos = i+1
    after_head = p.pos
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type not in (T.IDENT, T.STRING) or p._field_definition(i):
        p._field_error("PEX THICKNESS requires an original layer", i)
    p.pos = i
    name = p._parse_name(preserve_case=True)
    j = p._next_non_newline_index()
    if (i != after_head and t.type == T.IDENT and p._field_starts_statement(i)
            and p.tokens[j].value not in {"EQN", "NOMINAL"}):
        p.pos = after_head
        p._field_error("PEX THICKNESS requires an original layer", i)
    if t.type == T.IDENT and t.value in {"EQN", "NOMINAL"} and p.tokens[j].value not in {"EQN", "NOMINAL"}:
        p._field_error("PEX THICKNESS requires an original layer", i)
    layer = p._finish_node(ast.StringLiteral(name) if t.type == T.STRING else ast.LayerRef(name.upper()), i)
    if p._take_field_token(T.IDENT, "NOMINAL"):
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if (t.type not in (T.NUMBER, T.IDENT) and t.raw not in {"+", "-", "(", "$"} or p._field_definition(i)
                or t.type == T.IDENT and p._field_starts_statement(i)):
            p._field_error("PEX THICKNESS NOMINAL requires a value", i)
        p.pos = i
        return ast.PexThickness(layer, "NOMINAL", value=p._parse_expression(35, context="scalar"))
    if not p._take_field_token(T.IDENT, "EQN"):
        p._field_error("Expected EQN or NOMINAL after the thickness layer", j)
    i = p._next_non_newline_index()
    mode = p._finish_node(ast.OperationClause("RONLY"), i) if p._take_field_token(T.IDENT, "RONLY") else None
    i = p._next_non_newline_index()
    if not p._take_field_token(T.SYMBOL, "["):
        p._field_error("PEX THICKNESS EQN requires [", i)
    end = _boundary(p, i)
    return ast.PexThickness(layer, "EQN", mode, body=_Equation(p, end).sequence("]", 0))
