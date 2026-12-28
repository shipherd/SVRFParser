"""Parallel MOS extraction controls and effective property computations."""

from . import ast
from .exceptions import ParseError
from .layer_fields import boundary, issue, operand, signed_operand
from .measurement_fields import argument, head, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .pex_net_selectors import _boundary, _name_end
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "REDUCE", "PARALLEL", "MOS")}
_SWITCHES = {"YES", "NO"}
_KEYS = _SWITCHES | {"ALL", "SAMEWL", "R"}
_CONTROLS = {"EFF", "EFFECTIVE", "DEBUG", "WARN"}
_PROGRAM_WORDS = _CONTROLS | {"IF", "ELSE"}
_INVALID = "semantic.directive.invalid_value"
_RESISTANCE = "R requires a numeric resistance threshold"


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or boundary(p, i)


def _threshold(p, i):
    if p.tokens[i].type in NAME_PART_TYPES:
        j = _name_end(p, i)
        if p.tokens[j].raw in {":", "::"}:
            issue(p, j, "Incomplete qualified name")
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        issue(p, i, _RESISTANCE)
    j = p._next_non_newline_index(i+1) if p.tokens[i].raw in {"+", "-"} else i
    if p.tokens[j].type == T.NUMBER and end == j+1:
        return signed_operand(p, i, _RESISTANCE)
    quoted = False
    for j in range(i+1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            issue(p, i, _RESISTANCE)
    value = argument(p, _KEYS, "R", "a numeric resistance threshold", numeric=True)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _space(p, i):
    if p.tokens[i-1].end_offset == p.tokens[i].offset and p.tokens[i-1].type != T.NEWLINE:
        issue(p, i, "Separate PEX REDUCE PARALLEL MOS fields with whitespace")


def _option(p, i):
    _space(p, i)
    key = p.tokens[i].value
    p.pos = i+1
    values = []
    if key == "R":
        j = p._next_non_newline_index()
        if p.tokens[j].type != T.EOF:
            _space(p, j)
        values.append(_threshold(p, j))
    return p._finish_node(ast.GeometryOption(key, values), i)


def _declaration(p, block, start):
    kind = "EFFECTIVE"
    i = p._next_non_newline_index()
    if head(p, i, {"STR", "STRING"}):
        kind += " STRING"
        p.pos = i+1
    names = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
                or t.type == T.IDENT and t.value in _PROGRAM_WORDS
                or t.type == T.STRING and (not closed_string(t.raw) or "(" in t.value or ")" in t.value)
                or p.tokens[i+1].raw in {"(", ":", "::"}):
            p._field_error("Expected a simple EFFECTIVE property name", i)
        p.pos = i+1
        name = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
        names.append(p._finish_node(name, i))
        block.properties.append(t.value.upper())
        if not p._take_field_token(T.SYMBOL, ","):
            break
    return p._finish_node(ast.GeometryOption(kind, names), start)


def _debug(p, start):
    def instance():
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type != T.NUMBER or not t.raw.isdecimal():
            p._field_error("Expected a nonnegative DEBUG instance number", i)
        p.pos = i+1
        return p._finish_node(ast.NumberLiteral(t.value), i)

    ranges = []
    while True:
        low = instance()
        high = instance() if p._take_field_token(T.SYMBOL, "-") else None
        if high is not None and low.value >= high.value:
            p._field_error("DEBUG instance ranges must increase", p.pos-1)
        ranges.append((low, high))
        if not p._take_field_token(T.SYMBOL, ","):
            break
        if p._cur().type != T.NEWLINE and p.tokens[p.pos-1].end_offset == p._cur().offset:
            p._field_error("Expected whitespace after DEBUG comma", p.pos)
    return p._finish_node(ast.DeviceDebug(None, ranges), start)


def _unclosed(p, opening):
    # Keep computations inside the bad directive, but not the next rule or command.
    i = opening+1
    depth = 0
    while True:
        t = p.tokens[i]
        if t.type in {T.EOF, T.RULE_COMMENT, T.PREPROCESSOR} or t.raw == "}" and not depth:
            break
        if t.raw == "{":
            depth += 1
        elif t.raw == "}":
            depth -= 1
        elif t.type in {T.IDENT, T.STRING} and t.value not in _PROGRAM_WORDS:
            j = p._next_non_newline_index(i+1)
            if p.tokens[j].raw == "=":
                rhs = p._next_non_newline_index(j+1)
                if (rhs == j+1 and p.tokens[rhs].type == T.IDENT and p._field_starts_statement(rhs)
                        and p.tokens[rhs+1].raw != "("):
                    break
            elif p.tokens[j].raw != "(" and (p._field_definition(i) or p._field_starts_statement(i)):
                break
        i += 1
    t = p.tokens[opening]
    raise ParseError("Unclosed MOS property program", t.line, t.col, t, recovery_end=i, recovery_limit=i)


def _program(p, opening, close):
    p.pos = opening+1
    block = ast.PropertyBlock()
    while (i := p._next_non_newline_index()) < close and head(p, i, _CONTROLS):
        key = p.tokens[i].value
        p.pos = i+1
        if key == "DEBUG":
            control = _debug(p, i)
        elif key == "WARN":
            control = p._finish_node(ast.GeometryOption(key, []), i)
        else:
            control = _declaration(p, block, i)
        block.controls.append(control)

    if block.properties:
        # A control or branch keyword must be the first word on its line.
        # Braces do not count as words and ELSE IF is one branch header.
        first = True
        for j in range(opening+1, close):
            t = p.tokens[j]
            if t.type == T.NEWLINE or p.tokens[j-1].end_line < t.line:
                first = True
            if t.raw == "{":
                k = p._next_non_newline_index(j+1)
                if p.tokens[k].raw == "}":
                    p._field_error("Expected a nonempty conditional branch", k)
            if t.type != T.IDENT and t.type != T.STRING:
                continue
            if t.type == T.IDENT and t.value in _PROGRAM_WORDS:
                if not first and not (t.value == "IF" and p.tokens[j-1].value == "ELSE"):
                    p._field_error("Expected a program keyword at the start of a line", j)
                if p._field_definition(j) and t.value not in {"IF", "ELSE"}:
                    p._field_error("Quote reserved property names", j)
            first = False
    if i < close and block.properties:
        p.pos = i
        block.body = p._parse_property_block_body()
        if p.pos != close:
            p._field_error("Expected ']' after MOS property program", p.pos)
    elif i < close:
        # Preserve foreign programs for lossless formatting, not as valid computations.
        block.body.append(p._operation_clause(i, close))
    elif not block.controls:
        p._field_error("Empty MOS property program", close)
    p.pos = close+1
    return p._finish_node(block, opening)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if head(p, i, {"ALL"}) and not boundary(p, i):
        args.append(_option(p, i))
        i = p._next_non_newline_index()
    else:
        while not head(p, i, _KEYS) and not boundary(p, i):
            if p.tokens[i].type not in {T.IDENT, T.STRING}:
                issue(p, i, "Expected a MOS type or YES or NO")
            _space(p, i)
            args.append(operand(p, i, tag=True))
            i = p._next_non_newline_index()
    if not head(p, i, _SWITCHES) or boundary(p, i):
        issue(p, i, "Expected YES or NO in PEX REDUCE PARALLEL MOS")
    args.append(_option(p, i))
    i = p._next_non_newline_index()
    for key in ("SAMEWL", "R"):
        if head(p, i, {key}) and not boundary(p, i):
            args.append(_option(p, i))
            i = p._next_non_newline_index()

    block = None
    if p.tokens[i].raw == "[":
        close = p._segmenter.closing_bracket(i)
        if close is None:
            _unclosed(p, i)
        try:
            block = _program(p, i, close)
        except ParseError as error:
            error.recovery_end = close+1
            error.recovery_limit = p._next_non_newline_index(close+1)
            raise
        args.append(p._verbatim_tokens(i, close+1))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        issue(p, i, "Unexpected field after PEX REDUCE PARALLEL MOS")
    return ast.Directive(words, args, block, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            if arg.kind == "R":
                yield "scalar", arg.arguments[0]
        elif isinstance(arg, ast.AstNode):
            yield "literal", arg


_ORDER = {"EFFECTIVE": 0, "EFFECTIVE STRING": 0, "DEBUG": 1, "WARN": 2}
_VECTORS = {"EQUAL", "MIN", "MAX", "PROD", "SUM"}
_MATH = {"ABS", "EXP", "LOG", "POW", "SQRT", "TRUNC"}
_TVF = ("TVF_NUMERIC_FUNCTION::", "TVF_STRING_FUNCTION::")


def _reference(n, outputs):
    if isinstance(n, ast.LayerRef):
        return outputs.get(n.name.upper())
    if isinstance(n, ast.StringLiteral):
        return outputs.get(n.value.upper())
    return None


def _computations(block, outputs, report):
    assigned = set()
    dynamic = False
    work = [(s, "statement") for s in reversed(block.body)]
    while work:
        n, role = work.pop()
        if role == "statement":
            if isinstance(n, ast.LayerAssignment):
                name = n.name.upper()
                assigned.add(name)
                work.append((n.expression, "string" if name in outputs and outputs[name][1] else "number"))
            elif isinstance(n, ast.IfExpr):
                work.extend((s, role) for s in reversed(n.else_body))
                for condition, body in reversed([(n.condition, n.then_body), *n.elseifs]):
                    if not body:
                        report("statement", "Expected a nonempty conditional branch", condition)
                    work.extend((s, role) for s in reversed(body))
                    work.append((condition, "condition"))
            elif isinstance(n, ast.IfDef):
                work.extend((s, role) for s in reversed(n.else_body))
                work.extend((s, role) for s in reversed(n.then_body))
            elif isinstance(n, (ast.MacroCall, ast.Include)):
                dynamic = True
            elif isinstance(n, ast.FuncCall) and n.name.upper().startswith(_TVF):
                dynamic = True
            elif not isinstance(n, ast.ErrorNode):
                report("statement", "Expected an assignment or conditional", n)
            continue

        if role == "condition":
            if isinstance(n, ast.BinaryOp) and n.op in {"&&", "||"}:
                work.extend(((n.right, role), (n.left, role)))
            elif isinstance(n, ast.UnaryOp) and n.op == "!":
                work.append((n.operand, role))
            elif (isinstance(n, ast.ConstrainedExpr) and not n.modifiers and len(n.constraints) == 1
                  and n.constraints[0].op in {"<", "<=", "==", "!=", ">=", ">"}):
                work.extend(((n.constraints[0].value, "number"), (n.expr, "number")))
            else:
                report("condition", "Expected a logical comparison in IF", n)
            continue

        if isinstance(n, ast.FuncCall) and role != "vector":
            name = n.name.upper()
            if name.startswith(_TVF):
                if name.startswith("TVF_STRING_FUNCTION::") != (role == "string"):
                    report("type", "Incorrect TVF return type", n)
            elif name not in _VECTORS and name not in _MATH and name != "COUNT":
                report("function", "Unknown effective property function", n)
            elif len(n.args) != (0 if name == "COUNT" else 2 if name == "POW" else 1):
                report("function_arity", "Incorrect number of function arguments", n)
            else:
                entry = _reference(n.args[0], outputs) if n.args else None
                if entry and entry[1] and name in {"MIN", "MAX", "EQUAL"}:
                    if (name != "EQUAL") != (role == "string"):
                        report("type", "Incorrect vector function return type", n)
                elif role == "string":
                    report("type", "Expected a string-valued function", n)
                else:
                    work.extend((a, "vector" if name in _VECTORS else "number") for a in reversed(n.args))
        elif role == "string":
            report("type", "Expected a string-valued function", n)
        elif isinstance(n, ast.LayerRef) or _reference(n, outputs):
            entry = _reference(n, outputs)
            if role == "vector" and not entry:
                report("vector", "Expected an input property in vector expression", n)
            elif entry and entry[1]:
                report("type", "Expected a numeric property", n)
        elif isinstance(n, ast.BinaryOp) and n.op in {"+", "-", "*", "/"}:
            work.extend(((n.right, role), (n.left, role)))
        elif isinstance(n, ast.UnaryOp) and n.op in {"+", "-"}:
            work.append((n.operand, role))
        elif not isinstance(n, ast.NumberLiteral):
            if role == "vector":
                report("vector", "Invalid vector expression", n)
            else:
                report("expression", "Expected a numeric computation", n)
    if not dynamic:
        for name, (site, _) in outputs.items():
            if name not in assigned:
                report("unassigned", "Effective property is never assigned", site)


def _validate_program(v, block):
    def report(code, message, site):
        v.error("semantic.pex.parallel_mos." + code, message, site)

    if not block.properties:
        report("program", "Expected an EFFECTIVE declaration", (block.controls or block.body)[0])
        return
    outputs = {}
    seen = set()
    stage = 0
    for control in block.controls:
        kind = "DEBUG" if isinstance(control, ast.DeviceDebug) else control.kind
        if kind in seen:
            report("repeated", "Repeated effective property control", control)
        elif _ORDER[kind] < stage or _ORDER[kind] and not outputs:
            report("order", "Misplaced effective property control", control)
        stage = max(stage, _ORDER[kind])
        seen.add(kind)
        if _ORDER[kind]:
            continue
        for field in control.arguments:
            key = (field.value if isinstance(field, ast.StringLiteral) else field.name).upper()
            if key in outputs:
                report("duplicate_property", "Repeated effective property", field)
            else:
                outputs[key] = field, kind == "EFFECTIVE STRING"
    _computations(block, outputs, report)


def validate(v, node, scope):
    # NO is global and ignores all selectors and reduction parameters.
    if any(isinstance(a, ast.GeometryOption) and a.kind == "NO" for a in node.arguments):
        if node.property_block:
            v.error("semantic.pex.parallel_mos.disabled", "A MOS property program requires YES", node.property_block)
        return
    for role, value in fields(node):
        if role == "literal":
            if isinstance(value, ast.StringLiteral) and not value.value:
                v.error(_INVALID, "Expected a nonempty MOS type", value)
        else:
            v._validate_value(value, scope, context="scalar")
            lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
            x = constant_number(value, lookup=lookup, on_error=v.error)
            if x is not None and x <= 0:
                v.error(_INVALID, "R requires a positive resistance threshold", value)
    if node.property_block:
        _validate_program(v, node.property_block)
