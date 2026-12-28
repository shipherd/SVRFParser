"""LVS device reduction headers and the standard effective property language."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import head, no_extra_field, phrase
from .tokens import TokenType as T

_GENERIC = ["LVS", "REDUCE"]
_SPLIT = {"SEMI": "ALSO", "SAME": "ORDER", "WITHIN": "TOLERANCE", "MIX": "TYPES", "SP": "ALSO"}
_KINDS = {"PARALLEL", "SERIES", "SPLIT"}
_SWITCH = {"YES", "NO"}
_OPTIONS = _SWITCH | {"CELL"} | set(_SPLIT)
_CONTROLS = {"TOLERANCE", "VALUE", "EFFECTIVE", "EFF", "DEBUG", "WARN"}
_COMPARISONS = {"<", "<=", "=", "==", "!=", ">=", ">"}


def applies(words):
    return len(words) >= 2 and words[0] == "LVS" and words[1] == "REDUCE" and (len(words) == 2 or words[2] != "SEMI")


def _name(p, label, reserved=(), *, inside=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.STRING} or not t.value or
            t.type == T.IDENT and (t.value in reserved or not inside and
            (p._field_definition(i) or i != p.pos and p._field_starts_statement(i)))):
        p._field_error("Expected " + label + " in LVS REDUCE", i)
    p.pos = i + 1
    n = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
    return p._finish_node(n, i)


def _parameter(p, *, inside=False):
    if not p._take_field_token(T.SYMBOL, "("):
        return None
    val = _name(p, "a parameter", inside=inside)
    if not p._take_field_token(T.SYMBOL, ")"):
        p._field_error("Expected ')' in LVS REDUCE", p._next_non_newline_index())
    return val


def _control(p, i):
    t = p.tokens[i]
    if t.type != T.IDENT or t.value not in _CONTROLS or p.tokens[p._next_non_newline_index(i+1)].raw == "=":
        return None
    return "EFFECTIVE" if t.value == "EFF" else t.value


def _numeric(p, kind):
    i = p._next_non_newline_index()
    signed = p.tokens[i].raw in {"+", "-"}
    j = p._next_non_newline_index(i+1) if signed else i
    if p.tokens[j].type != T.NUMBER:
        p._field_error("Expected a numeric " + kind + " in LVS REDUCE", i)
    p.pos = j+1
    x = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-x if p.tokens[i].raw == "-" else x), i)


def _checks(p, kind):
    checks = []
    while True:
        i = p._next_non_newline_index()
        if p.tokens[i].type not in {T.IDENT, T.STRING} or _control(p, i):
            break
        if kind != "VALUE" and p.tokens[p._next_non_newline_index(i+1)].raw == "=":
            break
        name = _name(p, "a property", inside=True)
        parameter = _parameter(p, inside=True)
        op = value = None
        if kind == "VALUE":
            j = p._next_non_newline_index()
            op = p.tokens[j].raw
            if op not in _COMPARISONS:
                p._field_error("Expected a comparison in LVS REDUCE VALUE", j)
            p.pos = j+1
        if kind != "TOLERANCE STRING":
            value = _numeric(p, kind)
        checks.append(p._finish_node(ast.ReductionCheck(name, parameter, op, value), i))
    if not checks:
        p._field_error("Expected a property after " + kind, p._next_non_newline_index())
    return checks


def _program(p, opening, close):
    p.pos = opening+1
    block = ast.PropertyBlock()
    while (i := p._next_non_newline_index()) < close:
        kind = _control(p, i)
        if not kind:
            break
        p.pos = i+1
        if kind == "DEBUG":
            p.pos = i
            block.controls.append(p._device_debug(True))
            continue
        j = p._next_non_newline_index()
        if kind in {"EFFECTIVE", "TOLERANCE"} and head(p, j, {"STRING", "STR"}):
            kind += " STRING"
            p.pos = j+1
        fields = []
        if kind.startswith("EFFECTIVE"):
            while True:
                j = p._next_non_newline_index()
                if _control(p, j) or p._field_definition(j):
                    p._field_error("Expected an EFFECTIVE property name", j)
                prop = _name(p, "an EFFECTIVE property name", inside=True)
                fields.append(prop)
                block.properties.append(_text(prop).upper())
                if not p._take_field_token(T.SYMBOL, ","):
                    break
        elif kind != "WARN":
            fields = _checks(p, kind)
        block.controls.append(p._finish_node(ast.GeometryOption(kind, fields), i))

    i = p._next_non_newline_index()
    if i < close and block.properties:
        p.pos = i
        block.body = p._parse_property_block_body()
        if p.pos != close:
            p._field_error("Expected ']' after LVS REDUCE program", p.pos)
    elif i < close:
        # Keep legacy foreign programs readable, but don't treat them as equations.
        block.body.append(p._operation_clause(i, close))
    elif not block.controls:
        p._field_error("Empty LVS REDUCE program", close)
    p.pos = close+1
    return p._finish_node(block, opening)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    generic = words == _GENERIC
    split = words[2:] == ["SPLIT", "GATES"]
    if generic:
        i = p._next_non_newline_index()
        device = _name(p, "a component type", _KINDS | _SWITCH)
        args.append(p._finish_node(ast.DeviceSelector(device, _parameter(p)), i))
        i = p._next_non_newline_index()
        if not head(p, i, _KINDS):
            p._field_error("Expected PARALLEL, SERIES or SPLIT GATES in LVS REDUCE", i)
        kind = p.tokens[i].value
        p.pos = i+1
        pins = []
        if kind == "SERIES":
            pins = [_name(p, "a series pin", _SWITCH | {"CELL"}) for _ in range(2)]
        if kind == "SPLIT":
            phrase(p, ("GATES",), "SPLIT")
            kind = "SPLIT GATES"
        args.append(p._finish_node(ast.GeometryOption(kind, pins), i))

    i = p._next_non_newline_index()
    if head(p, i, _SWITCH):
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    elif not generic:
        p._field_error("Expected YES or NO in LVS REDUCE", i)

    while True:
        i = p._next_non_newline_index()
        if not head(p, i, _OPTIONS):
            break
        key = p.tokens[i].value
        p.pos = i+1
        fields = []
        if key == "CELL" and generic:
            phrase(p, ("LIST",), "CELL")
            key = "CELL LIST"
            fields.append(_name(p, "a cell list", _SWITCH))
        elif split and key in _SPLIT:
            phrase(p, (_SPLIT[key],), key)
            key += " " + _SPLIT[key]
        else:
            p._field_error("Unexpected option in LVS REDUCE", i)
        args.append(p._finish_node(ast.GeometryOption(key, fields), i))

    block = None
    if p.tokens[i].raw == "[":
        close = p._segmenter.closing_bracket(i)
        if close is None:
            p._field_error("Unclosed LVS REDUCE program", i)
        try:
            block = _program(p, i, close)
        except ParseError as error:
            error.recovery_end = close+1
            error.recovery_limit = p._next_non_newline_index(close+1)
            raise
        args.append(p._verbatim_tokens(i, close+1))
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "[":
            p._field_error("Repeated LVS REDUCE program", j)
    no_extra_field(p, "LVS REDUCE")
    return ast.Directive(words, args, block, **p._loc(start))


def _text(name):
    return name.value if isinstance(name, ast.StringLiteral) else name.name


_MOS = frozenset("M MN MP ME MD LDD LDDN LDDP LDDE LDDD".split())
_PINS = {
    "M": {"S": "S", "SOURCE": "S", "D": "D", "DRAIN": "D"},
    "Q": {"C": "C", "COLLECTOR": "C", "E": "E", "EMITTER": "E"},
    "R": {"P": "P", "POS": "P", "N": "N", "NEG": "N"},
}
_VECTOR = {"MIN", "MAX", "PROD", "SUM", "EQUAL"}
_ORDER = {"TOLERANCE": 0, "TOLERANCE STRING": 0, "VALUE": 1, "EFFECTIVE": 2, "EFFECTIVE STRING": 2,
          "DEBUG": 3, "WARN": 4}


def _validate_program(block, report):
    stage = 0
    headers, tests, outputs = set(), set(), {}
    for control in block.controls:
        kind = "DEBUG" if isinstance(control, ast.DeviceDebug) else control.kind
        if kind in headers:
            report("repeated", "Repeated reduction control", control)
        elif _ORDER[kind] < stage or _ORDER[kind] >= 3 and not outputs:
            report("order", "Misplaced reduction control", control)
        stage = max(stage, _ORDER[kind])
        headers.add(kind)
        if kind in {"DEBUG", "WARN"}:
            continue
        for field in control.arguments:
            if isinstance(field, ast.ReductionCheck):
                param = _text(field.parameter).upper() if field.parameter else None
                key = kind == "VALUE", _text(field.property_name).upper(), param
                if key in tests:
                    report("duplicate_test", "Repeated reduction property test", field)
                tests.add(key)
                if kind == "TOLERANCE" and field.value.value < 0:
                    report("tolerance", "A reduction tolerance cannot be negative", field.value)
            else:
                key = _text(field).upper()
                if key in outputs:
                    report("duplicate_property", "Repeated effective property", field)
                else:
                    outputs[key] = field

    assigned = set()
    dynamic = False
    for stmt in block.body:
        if isinstance(stmt, ast.OperationClause):
            report("program", "Expected an EFFECTIVE declaration before property computations", stmt)
        for n in stmt.walk():
            if isinstance(n, ast.LayerAssignment):
                assigned.add(n.name.upper())
            elif isinstance(n, ast.FuncCall):
                name = n.name.upper()
                if name.startswith(("TVF_NUMERIC_FUNCTION::", "TVF_STRING_FUNCTION::")):
                    dynamic = True
                elif (name in _VECTOR and len(n.args) != 1) or (name == "COUNT" and n.args):
                    report("function_arity", "Incorrect number of reduction function arguments", n)
            elif isinstance(n, (ast.MacroCall, ast.Include)):
                dynamic = True
    if not dynamic:
        for name, site in outputs.items():
            if name not in assigned:
                report("unassigned", "Effective property is never assigned", site)


def validate(v, node):
    def report(suffix, message, site):
        v.error("semantic.reduce." + suffix, message, site)

    options = set()
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            continue
        if arg.kind in options:
            report("repeated", "Repeated reduction option", arg)
        if arg.kind == "SERIES":
            device = _text(node.arguments[0].component_type).upper()
            family = "M" if device in _MOS else "R" if device in {"R", "C", "D"} else device
            pins = _PINS.get(family)
            names = []
            for pin in arg.arguments:
                name = _text(pin).upper()
                if pins and name not in pins:
                    report("pin", "Invalid built-in series pin", pin)
                names.append(pins.get(name, name) if pins else name)
            if names[0] == names[1]:
                report("duplicate_pin", "Series reduction requires distinct pins", arg.arguments[1])
        if arg.kind == "CELL LIST" and "SPLIT GATES" in options:
            report("cell_scope", "SPLIT GATES cannot be restricted to a cell list", arg)
        if "NO" in options:
            report("disabled", "NO excludes reduction options and programs", arg)
        options.add(arg.kind)
    if node.property_block:
        if "NO" in options:
            report("disabled", "NO excludes reduction options and programs", node.property_block)
        else:
            _validate_program(node.property_block, report)
