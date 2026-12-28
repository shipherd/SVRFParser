"""Standalone fill optimizer definitions, not the OPTIMIZER use sites."""

from math import isclose, isfinite

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, layer_operand_key, spelled_name
from .property_fields import LAYER_FUNCTIONS, OPENERS
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("DFM", "SPEC", "FILL", "OPTIMIZER")}
_COMMAND = "DFM SPEC FILL OPTIMIZER"
_OPTIONS = ("TOMAX", "NOEMPTY", "WINDOW", "STEP", "BACKUP", "INSIDE", "MERGED", "MAGNITUDE", "GRADIENT")
_KEYS = set(_OPTIONS) | {"ABSOLUTE", "RELATIVE", "CORNER", "ALL", "BY"}
_DIMS = {"NOEMPTY", "WINDOW", "STEP"}
_UPPER = {"<", "<="}
_LOWER = {">", ">="}
_CODE = "semantic.dfm_optimizer."


def _inside(p, i):
    return head(p, i, {"INSIDE"}) and head(p, p._next_non_newline_index(i+1), {"OF"})


def _infix(p, i):
    # A dimension before INSIDE OF belongs here, but the lhs of A INSIDE B does not.
    return next_field_infix(p, i) and not _inside(p, atom_end(p, i))


def _key(p, i):
    if head(p, i, _KEYS) and not _infix(p, i):
        key = p.tokens[i].value
        if key != "INSIDE" or _inside(p, i):
            return key
    return None


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words) and not _inside(p, end)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or _infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while True:
        # INSIDE and LAYER can otherwise look like two independent statements.
        if _inside(p, end):
            layer = p._next_non_newline_index(p._next_non_newline_index(end+1)+1)
            if head(p, layer, {"LAYER"}):
                end = p._next_non_newline_index(layer+1)
                continue
        if _boundary(p, end):
            break
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    # Definition lookahead can span a trailing qualifier and the next row.
    if p.tokens[end].type in NAME_PART_TYPES:
        tail = end+1
        while p.tokens[tail].raw in {":", "::"} and p.tokens[tail+1].type in NAME_PART_TYPES:
            tail += 2
        if p.tokens[tail].raw in {":", "::"} and p.tokens[tail+1].type == T.NEWLINE:
            if i == end:
                i = tail
            end = p._next_non_newline_index(tail+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, *, optimizer=False):
    t = p.tokens[i]
    if (t.type not in NAME_PART_TYPES or optimizer and t.type == T.NUMBER or
            t.type == T.STRING and not t.value or _key(p, i) or _boundary(p, i)):
        _issue(p, i, "Expected an optimizer name" if optimizer else "Expected an analysis layer")
    p.pos = i
    if t.type == T.STRING and p.tokens[i+1].raw not in {":", "::"}:
        p.pos += 1
        value = ast.StringLiteral(t.value)
    elif optimizer:
        p._parse_name(preserve_case=True)
        value = ast.TraceName("".join(t.raw for t in p.tokens[i:p.pos] if t.type != T.NEWLINE))
    elif t.type == T.NUMBER:
        p.pos += 1
        value = ast.NumberLiteral(t.value)
    else:
        name = p._parse_name()
        value = ast.LayerRef(spelled_name(p.tokens, i, p.pos, name))
    return p._finish_node(value, i)


def _formula(p, start):
    i = p._next_non_newline_index(start+1)
    t = p.tokens[i]
    if (t.raw in {"]", "}"} or t.type == T.EOF or p._field_definition(i)
            or t.type == T.PREPROCESSOR and t.value not in OPENERS
            or _boundary(p, i) and p._segmenter.closing_bracket(start) is None
            and p.tokens[i+1].raw != "("):
        _issue(p, i, "Expected a fill optimizer expression")
    p.pos = i
    expr = p._parse_expression(0, stop_tokens={"]"}, stop_on_newline=False, context="dfm_property")
    if not p._take_field_token(T.SYMBOL, "]"):
        _issue(p, p._next_non_newline_index(), "Expected ] after fill optimizer expression")
    if any(t.type == T.STRING for t in p.tokens[i:p.pos]):
        for x in expr.walk():
            if isinstance(x, ast.LayerRef) and ":" in x.name and x.source_text:
                x.name = SpelledName(x.name, x.source_text)
    return p._finish_node(ast.BracketExpr([expr]), start)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _number(p, key, optional=False):
    i = p._next_non_newline_index()
    end = scalar_end(p, i, _reserved)
    # A continuation operator can otherwise pull the following statement into a broken dimension.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        if optional:
            return None
        _issue(p, i, key + " requires a numeric value")
    return argument(p, _KEYS, key, "a numeric value", numeric=True, optional=optional)


def _bound(p, start, key):
    p.pos = start+1
    return p._finish_node(ast.Constraint(p.tokens[start].value, _number(p, key)), start)


def _option(p, i, key):
    p.pos = i+1
    args = []
    if key in _DIMS:
        args.append(_number(p, key))
        if (second := _number(p, key, optional=True)) is not None:
            args.append(second)
    elif key == "INSIDE":
        for word in ("OF", "LAYER"):
            if not p._take_field_token(T.IDENT, word):
                _issue(p, p._next_non_newline_index(), "Expected " + word)
        key = "INSIDE OF LAYER"
        if _key(p, j := p._next_non_newline_index()) == "BY":
            p.pos = j+1
            if not p._take_field_token(T.IDENT, "POLYGON"):
                _issue(p, p._next_non_newline_index(), "Expected POLYGON after BY")
            key += " BY POLYGON"
        args.append(_name(p, p._next_non_newline_index()))
    elif key == "MERGED":
        if _key(p, j := p._next_non_newline_index()) == "ALL":
            p.pos = j+1
            key += " ALL"
        else:
            while p.tokens[j].type == T.STRING and not _boundary(p, j):
                if not p.tokens[j].value:
                    _issue(p, j, "Expected a nonempty fill shape name")
                p.pos = j+1
                args.append(p._finish_node(ast.StringLiteral(p.tokens[j].value), j))
                j = p._next_non_newline_index()
            if not args:
                _issue(p, j, "MERGED requires ALL or quoted shape names")
    elif key in {"MAGNITUDE", "GRADIENT"}:
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "[":
            args.append(_formula(p, j))
        elif p.tokens[j].raw == "<":
            args.append(_bound(p, j, key))
        else:
            _issue(p, j, key + " requires < or a bracketed expression")
        if (mode := _key(p, j := p._next_non_newline_index())) in {"ABSOLUTE", "RELATIVE"}:
            p.pos = j+1
            args.append(p._finish_node(ast.GeometryOption(mode, []), j))
        if key == "GRADIENT" and _key(p, j := p._next_non_newline_index()) == "CORNER":
            p.pos = j+1
            args.append(p._finish_node(ast.GeometryOption("CORNER", []), j))
    return p._finish_node(ast.GeometryOption(key, args), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = [_name(p, p._next_non_newline_index(), optimizer=True)]
    while p.tokens[i := p._next_non_newline_index()].type in NAME_PART_TYPES:
        args.append(_name(p, i))
    if len(args) == 1 or p.tokens[i].raw != "[":
        _issue(p, i, "Expected analysis layers and a bracketed optimizer expression")
    args.append(_formula(p, i))
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        args.append(_formula(p, i))
        if p.tokens[i := p._next_non_newline_index()].raw == "[":
            args.append(_formula(p, i))
    elif (op := p.tokens[i].raw) in _LOWER | _UPPER:
        args.append(_bound(p, i, _COMMAND))
        if op in _LOWER and p.tokens[i := p._next_non_newline_index()].raw in _UPPER:
            args.append(_bound(p, i, _COMMAND))

    seen = set()
    previous = -1
    while (key := _key(p, i := p._next_non_newline_index())) in _OPTIONS:
        rank = _OPTIONS.index(key)
        if (rank <= previous or key == "NOEMPTY" and "TOMAX" not in seen
                or key in {"STEP", "BACKUP"} and "WINDOW" not in seen):
            _issue(p, i, "Misplaced fill optimizer option")
        args.append(_option(p, i, key))
        previous = rank
        seen.add(key)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected fill optimizer field")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    yield "literal", node.arguments[0]
    for item in node.arguments[1:]:
        if isinstance(item, ast.GeometryOption):
            for x in item.arguments:
                if item.kind.startswith("INSIDE"):
                    yield "layer", x
                elif item.kind == "MERGED":
                    yield "literal", x
                elif isinstance(x, ast.BracketExpr):
                    yield "dfm_value", x.items[0]
                elif not isinstance(x, ast.GeometryOption):
                    yield "scalar", x.value if isinstance(x, ast.Constraint) else x
        elif isinstance(item, ast.BracketExpr):
            yield "dfm_value", item.items[0]
        elif isinstance(item, ast.Constraint):
            yield "scalar", item.value
        else:
            yield "layer", item


def _check_formula(v, item, inputs, primary):
    found = False
    for x in item.walk():
        if isinstance(x, ast.LayerRef) and x.name == "_FILL_":
            found = True
            if not primary:
                v.error(_CODE+"fill", "_FILL_ is not an optimizer limit input", x)
        if primary and isinstance(x, ast.FuncCall) and x.name == "PROPERTY":
            v.error(_CODE+"property", "PROPERTY is not available in the optimization expression", x)
        if isinstance(x, ast.FuncCall) and x.name == "ANGLE":
            v.error(_CODE+"measurement", "ANGLE is not an optimizer measurement", x)
        if isinstance(x, ast.FuncCall) and x.name in LAYER_FUNCTIONS and x.args:
            layer = x.args[0]
            ref = layer_operand_key(layer)
            if ref is not None and ref != (False, "_FILL_") and None not in inputs and ref not in inputs:
                v.error(_CODE+"input", "Expected a declared analysis layer", layer)
    if primary and not found:
        v.error(_CODE+"fill", "Optimizer expression requires _FILL_", item)


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    formula_scope = scope.child()
    formula_scope.define_layer("_FILL_")
    for role, value in fields(node):
        if role != "literal":
            v._validate_value(value, formula_scope if role == "dfm_value" else scope, context=role)

    inputs, options, limits = set(), {}, []
    formula = None
    for x in node.arguments[1:]:
        if isinstance(x, ast.GeometryOption):
            options[x.kind] = x
        elif formula is not None:
            limits.append(x)
        elif isinstance(x, ast.BracketExpr):
            formula = x
            _check_formula(v, x, inputs, True)
        else:
            ref = layer_operand_key(x)
            if ref is not None and ref in inputs:
                v.error(_CODE+"input", "Repeated analysis layer", x)
            inputs.add(ref)

    def number(x):
        if isinstance(x, ast.BracketExpr):
            _check_formula(v, x, inputs, False)
            return constant_number(x.items[0], lookup=lookup)
        return constant_number(x.value, lookup=lookup, on_error=v.error)

    tomax = options.get("TOMAX")
    if not limits and not ("MAGNITUDE" in options or "GRADIENT" in options):
        v.error(_CODE+"goal", "Expected an optimization limit, MAGNITUDE or GRADIENT", formula)
    if tomax and (not limits or "MAGNITUDE" in options or "GRADIENT" in options):
        v.error(_CODE+"goal", "TOMAX requires an optimization limit without MAGNITUDE or GRADIENT", tomax)
    if len(limits) == 1 and isinstance(limits[0], ast.Constraint) and (limits[0].op in _UPPER) != bool(tomax):
        v.error(_CODE+"goal", "A single upper bound requires TOMAX; a single lower bound excludes it", limits[0])
    values = [number(x) for x in limits]
    width = None
    if len(limits) == 2:
        if None not in values:
            width = values[1] - values[0]
            if width < 0:
                v.error(_CODE+"interval", "Reversed optimization interval", limits[1])
        if not tomax:
            for key, opt in options.items():
                if key == "WINDOW" or key.startswith("INSIDE"):
                    v.error(_CODE+"goal", "A windowed optimization range requires TOMAX", opt)
                    break

    window = None
    for key, opt in options.items():
        if key in _DIMS:
            dims = [constant_number(x, lookup=lookup, on_error=v.error) for x in opt.arguments]
            for x, val in zip(opt.arguments, dims):
                if val is not None and val <= 0:
                    v.error(_CODE+"dimension", "Expected a positive optimizer dimension", x)
            if key == "WINDOW":
                window = dims if len(dims) == 2 else dims*2
            if key == "STEP":
                for axis, size in enumerate(window):
                    index = axis if len(dims) == 2 else 0
                    step = dims[index]
                    if size and size > 0 and step and step > 0:
                        ratio = size/step
                        if ratio < 1 or not isfinite(ratio) or not isclose(ratio, round(ratio)):
                            v.error(_CODE+"step", "WINDOW must be a multiple of STEP", opt.arguments[index])
                            break
    magnitude = None
    if "MAGNITUDE" in options:
        site = options["MAGNITUDE"].arguments[0]
        magnitude = number(site)
        if magnitude is not None and (magnitude <= 0 or width is not None and width >= 0 and magnitude >= width):
            v.error(_CODE+"magnitude", "Expected a positive magnitude smaller than the optimization range", site)
    if "GRADIENT" in options:
        site = options["GRADIENT"].arguments[0]
        gradient = number(site)
        if gradient is not None and magnitude is not None and gradient >= magnitude:
            v.error(_CODE+"gradient", "GRADIENT must be smaller than MAGNITUDE", site)
