"""Numeric calculations and report fields of the net area ratio operations."""

from . import ast
from .measurement_fields import argument, bounds, head, phrase
from .name_syntax import layer_operand_key
from .scalar_values import constant_number
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

BASE = "NET AREA RATIO"
OPS = {BASE, BASE+" ACCUMULATE", BASE+" COUPLED"}
_CMP = PARSER_SPEC.table("comparison_symbols")
_KEYS = {"RDB", "ACCUMULATE", "MAG", "BY", "DETAILED", "MAXIMUM", "INSIDE", "UNIQUE"}
_PRECEDENCE = {"+": 1, "-": 1, "||": 1, "&&": 1, "*": 2, "/": 2, "^": 2}
GEOMETRY = {"AREA", "PERIMETER", "COUNT", "VALUE"}
MATH = {"SQRT", "EXP", "LOG", "SIN", "COS", "TAN", "MIN", "MAX"}


def _qualifier(p, i):
    if head(p, i, {"SCALE", "COUNT", "PERIMETER"}):
        word = p.tokens[i].value
        if head(p, p._next_non_newline_index(i+1), {"BY" if word == "SCALE" else "ONLY"}):
            return word
    return None


def take_input(p, inputs):
    start = i = p._next_non_newline_index()
    over = head(p, i, {"OVER"})
    if over:
        i = p._next_non_newline_index(i+1)
    t = p.tokens[i]
    if t.type not in (T.IDENT, T.STRING, T.NUMBER):
        if not over:
            return False
        p.pos = i
        layer = argument(p, _KEYS | {"OVER"}, "Ratio OVER", "a denominator layer", layer=True)
    else:
        end = p._segmenter.scan_name_end(i)
        if not over and (end is None or not _qualifier(p, end)):
            return False
        if p._field_definition(i) or head(p, i, _KEYS | {"OVER"}):
            if over:
                p.pos = start+1
                p._field_error("Ratio OVER requires a denominator layer", i)
            return False
        p.pos = i
        name = p._parse_name()
        if p.pos == i+1 and t.type == T.NUMBER:
            layer = ast.NumberLiteral(t.value)
        else:
            layer = ast.StringLiteral(name) if t.type == T.STRING and p.pos == i+1 else ast.LayerRef(name)
        p._finish_node(layer, i)
    scale = mode = None
    while (k := _qualifier(p, j := p._next_non_newline_index())) is not None:
        p.pos = j+1
        if k == "SCALE":
            if scale is not None:
                p._field_error("Repeated ratio SCALE BY", j)
            phrase(p, ("BY",), k)
            scale = _value(p)
        else:
            if mode is not None:
                p._field_error("Conflicting ratio measurement modes", j)
            phrase(p, ("ONLY",), k)
            mode = k+" ONLY"
    inputs.append(p._finish_node(ast.RatioInput(layer, over, scale, mode), start))
    return True


def _value(p, minimum=0, depth=0):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if depth > 128:
        p._field_error("Ratio formula nesting limit exceeded", i)
    if p._field_definition(i):
        p._field_error("Expected a ratio formula value", i)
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
                        args.append(_value(p, depth=depth+1))
                        if not p._take_field_token(T.SYMBOL, ","):
                            break
                    if not p._take_field_token(T.SYMBOL, ")"):
                        p._field_error("Expected ) in ratio formula")
                left = ast.FuncCall(name, args)
    elif t.raw in {"+", "-", "!", "~"}:
        left = ast.UnaryOp(t.raw, _value(p, 3, depth+1))
    elif t.raw == "(":
        left = _value(p, depth=depth+1)
        if not p._take_field_token(T.SYMBOL, ")"):
            p._field_error("Expected ) in ratio formula")
    else:
        p.pos = i
        p._field_error("Expected a ratio formula value", i)
    p._finish_node(left, i)
    while True:
        j = p._next_non_newline_index()
        op = p.tokens[j].raw
        bp = _PRECEDENCE.get(op, -1)
        if bp < minimum:
            return left
        p.pos = j+1
        right = _value(p, bp+1, depth+1)
        left = p._finish_node(ast.BinaryOp(op, left, right), i)


def _layer(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type not in (T.IDENT, T.STRING, T.NUMBER) or head(p, i, _KEYS)
            or p._field_definition(i) or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i)):
        return None
    if i and p.tokens[i-1].type == T.NEWLINE:
        end = p._segmenter.scan_name_end(i)
        if end is None or (p.tokens[end-1].type != T.NEWLINE and p._segmenter.infix_after_input(end)):
            return None
    p.pos = i
    val = p._parse_name()
    leaf = ast.StringLiteral(val) if t.type == T.STRING and p.pos == i+1 else ast.LayerRef(val)
    return p._finish_node(leaf, i)


def _report(p, start):
    only = p._take_field_token(T.IDENT, "ONLY")
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type == T.PREPROCESSOR:
        # The conditional tail parser keeps split fields as source clauses.
        return p._finish_node(ast.GeometryOption("RDB ONLY" if only else "RDB", []), start)
    val = None if head(p, i, _KEYS) else p._literal_field(path=True)
    if val is None:
        p._field_error("Ratio RDB requires an output filename", i)
    dest = p._finish_node(ast.StringLiteral(str(val)), i)
    fields = []
    while True:
        i = p._next_non_newline_index()
        if head(p, i, {"MAG"}):
            p.pos = i+1
            v = argument(p, _KEYS, "Ratio MAG", "a numeric value", numeric=True)
            fields.append(p._finish_node(ast.GeometryOption("MAG", [v]), i))
        elif head(p, i, {"BY"}) and head(p, p._next_non_newline_index(i+1), {"LAYER"}):
            p.pos = i+1
            phrase(p, ("LAYER",), "BY")
            k = "BY LAYER DETAILED" if p._take_field_token(T.IDENT, "DETAILED") else "BY LAYER"
            fields.append(p._finish_node(ast.GeometryOption(k, []), i))
        elif (layer := _layer(p)) is not None:
            maximum = None
            if p._take_field_token(T.IDENT, "MAXIMUM"):
                maximum = argument(p, _KEYS, "Ratio MAXIMUM", "a numeric value", numeric=True)
            fields.append(p._finish_node(ast.RatioReportLayer(layer, maximum), i))
        else:
            break
    return p._finish_node(ast.RatioReport(dest, only, fields), start)


def take_field(p, op, modifiers, constraints):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i+1
        value = _value(p)
        if not p._take_field_token(T.SYMBOL, "]"):
            p._field_error("Expected ] after ratio formula")
        modifiers.append(p._finish_node(ast.BracketExpr([value]), i))
    elif t.type == T.SYMBOL and t.value in _CMP:
        constraints.extend(bounds(p, _KEYS, op, numeric=True))
    elif head(p, i, {"RDB"}):
        p.pos = i+1
        modifiers.append(_report(p, i))
    elif head(p, i, {"ACCUMULATE"}):
        p.pos = i+1
        layers = []
        while (layer := _layer(p)) is not None:
            layers.append(layer)
        modifiers.append(p._finish_node(ast.GeometryOption("ACCUMULATE", layers), i))
    elif head(p, i, {"INSIDE"}) and head(p, p._next_non_newline_index(i+1), {"OF"}):
        p.pos = i+1
        phrase(p, ("OF", "LAYER"), "INSIDE")
        layers = [argument(p, _KEYS, "INSIDE OF LAYER", "a layer", layer=True)]
        if head(p, j := p._next_non_newline_index(), {"BY"}) and head(p, p._next_non_newline_index(j+1), {"NET"}):
            p.pos = j+1
            phrase(p, ("NET",), "BY")
            layers.append(p._finish_node(ast.GeometryOption("BY NET", []), j))
        modifiers.append(p._finish_node(ast.GeometryOption("INSIDE OF LAYER", layers), i))
    elif op == BASE+" COUPLED" and head(p, i, {"UNIQUE"}):
        p.pos = i+1
        modifiers.append(p._finish_node(ast.GeometryOption("UNIQUE", []), i))
    else:
        return False
    return True


def formula_fields(value):
    if isinstance(value, ast.BracketExpr):
        return [(v, "ratio_value") for v in value.items]
    if isinstance(value, ast.FuncCall):
        return [(v, "layer" if value.name in GEOMETRY else "ratio_value") for v in value.args]
    if isinstance(value, ast.UnaryOp):
        return [(value.operand, "ratio_value")]
    if isinstance(value, ast.BinaryOp):
        return [(value.left, "ratio_value"), (value.right, "ratio_value")]
    return None


def validate_ratio(v, node, in_macro):
    inputs = node.operands
    keys = {layer_operand_key(a.layer if isinstance(a, ast.RatioInput) else a) for a in inputs}
    flags = {}
    split = any(isinstance(m, (ast.IfDef, ast.IfExpr, ast.OperationClause)) for m in node.modifiers)

    def issue(kind, text, site):
        v.error("semantic.ratio." + kind, text, site)

    def check_input(site):
        key = layer_operand_key(site)
        if key is not None and keys and None not in keys and key not in keys and not in_macro and not split:
            issue("input", "Expected a layer from this ratio's input list", site)

    over = False
    for i, a in enumerate(inputs):
        if isinstance(a, ast.RatioInput) and a.over:
            if not i or over:
                issue("over", "OVER must follow a numerator and can appear only once", a)
            over = True
    if node.op != BASE and len(inputs) > 2:
        issue("input_count", "This ratio requires exactly two input layers", inputs[2])
    for m in node.modifiers:
        if isinstance(m, ast.BracketExpr):
            kind = "formula"
            for call in m.walk():
                if not isinstance(call, ast.FuncCall):
                    continue
                name = call.name
                geo = GEOMETRY - {"VALUE"} if node.op == BASE else {"VALUE"} if node.op.endswith("ACCUMULATE") else {"AREA"}
                if name not in geo and name not in MATH:
                    issue("function", "Function is not defined for this ratio form", call)
                    continue
                arity = 0 if node.op.endswith("COUPLED") and name == "AREA" else 2 if name in {"MIN", "MAX"} else 1
                if len(call.args) != arity:
                    issue("arity", "Incorrect number of arguments to ratio function", call)
                elif name in geo and arity:
                    arg = call.args[0]
                    if not isinstance(arg, (ast.LayerRef, ast.StringLiteral, ast.NumberLiteral)):
                        issue("input", "Expected an input layer, not a calculation", arg)
                    else:
                        check_input(arg)
        elif isinstance(m, ast.RatioReport):
            kind = "RDB"
            layers = [f for f in m.fields if isinstance(f, ast.RatioReportLayer)]
            for f in m.fields:
                if isinstance(f, ast.RatioReportLayer):
                    check_input(f.layer)
                    x = constant_number(f.maximum)
                    if x is not None and (x < 0 or not x.is_integer()):
                        issue("maximum", "MAXIMUM requires a non-negative integer", f.maximum)
                elif f.kind == "MAG":
                    x = constant_number(f.arguments[0])
                    if x is not None and x <= 0:
                        issue("mag", "MAG must be positive", f.arguments[0])
                elif not layers and not split:
                    issue("by_layer", "BY LAYER requires a report layer", f)
            if any(c.op == "==" and constant_number(c.value) == 0 for c in node.constraints):
                issue("zero_report", "RDB cannot be used with == 0", m)
        elif isinstance(m, ast.GeometryOption):
            kind = m.kind
        else:
            continue
        if kind in flags:
            issue("duplicate", "Repeated ratio field", m)
        if node.op != BASE and kind not in ({"formula", "UNIQUE"} if node.op.endswith("COUPLED") else {"formula"}):
            issue("option", "Field is not available in this ratio form", m)
        flags[kind] = m
    if split:
        return
    if inputs and (len(inputs) == 1 or node.op != BASE) and "formula" not in flags:
        issue("formula", "This ratio form requires a bracketed calculation", node)
    acc = flags.get("ACCUMULATE")
    named = len(acc.arguments) if acc is not None else 0
    if "INSIDE OF LAYER" in flags and (named or "RDB" in flags):
        issue("inside", "INSIDE OF LAYER excludes RDB and named ACCUMULATE layers", flags["INSIDE OF LAYER"])
    if named > 1 and "RDB" not in flags:
        issue("accumulate", "Multiple accumulation layers require RDB", acc)
