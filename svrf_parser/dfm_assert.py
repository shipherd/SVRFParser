"""Typed DFM assertions. Brackets contain restrictions, not executable expressions."""

from . import ast, directive_scalars, measurement_fields as mf
from .database_units import off_database_grid
from .exceptions import ParseError
from .keywords import _DRC_MODIFIERS
from .macro_arguments import DirectBindings, numeric_argument
from .name_syntax import (NAME_PART_TYPES, SpelledName, ascii_name_key, connect_layer_key,
                          layer_name_key, name_from_span, spelled_name)
from .numeric_expression import RoundedFraction, integral_operand
from .offgrid import layer_type
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .semantic_connect_layers import ConnectivityLayers
from .semantic_macros import distinct_params
from .tokens import TokenType as T


HEADS = {("DFM", "ASSERT")}
_FORMS = {"LAYERS", "NUMBER", "SCOPE"}
_SCOPE = {"GLOBAL", "LOCAL"}
_LAYERS = _SCOPE | {"EDGE", "ERROR", "NODAL", "ORIGINAL", "POLYGON"}
_NUMBER = {"POSITIVE", "NONNEGATIVE", "NONZERO", "INTEGER", "GRID"}
_NUM_KEYS = _FORMS | _NUMBER
_CODE = "semantic.dfm_assert."


def _name_end(p, i):
    end = i + 1
    if p.tokens[i].type in {T.IDENT, T.STRING}:
        while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
            end += 2
    return end


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    # A dangling qualifier must not turn the next definition into part of this name.
    if t.type in {T.IDENT, T.STRING} and p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    return t.raw != "[" and directive_scalars.boundary(p, i, field=field)


def _recovery_end(p, end):
    # A qualified suffix or a definition inside a group cannot start a statement.
    while not _boundary(p, end):
        if p.tokens[end].type in {T.IDENT, T.STRING}:
            end = _name_end(p, end) - 1
        elif p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            after = mf.atom_end(p, end)
            if after is not None:
                end = after - 1
        end = p._next_non_newline_index(end+1)
    return end


def _issue(p, i, message, start=None):
    end = _recovery_end(p, i if start is None else start)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _flag(p, i):
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _restrictions(p, start, choices):
    i = p._next_non_newline_index(start + 1)
    flags = []
    seen = set()
    while not flags or p.tokens[i].raw != "]":
        if not mf.head(p, i, choices) or p.tokens[i].value in seen:
            close = p._segmenter.closing_bracket(start)
            after = p._next_non_newline_index(close+1) if close is not None else i
            _issue(p, i, "Expected a DFM ASSERT restriction", after)
        seen.add(p.tokens[i].value)
        flags.append(_flag(p, i))
        i = p._next_non_newline_index()
    p.pos = i + 1
    return p._finish_node(ast.BracketExpr(flags), start)


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or mf.head(p, i, _NUM_KEYS) or _boundary(p, i, field=True)


def _number(p, i, name_end):
    end = mf.scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = mf.scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric expression in DFM ASSERT")
    # Check grouped operands too: the printer may remove redundant parentheses.
    depth = 0
    split_sign = False
    previous = p.tokens[i]
    for j in range(i, end):
        t = p.tokens[j]
        if t.type == T.NEWLINE:
            if previous.raw in {"+", "-"}:
                split_sign = True
            continue
        if t.raw == "(":
            # A function-like namespace does not own a separate group.
            if (not depth and j >= i+3 and p.tokens[j-2].raw in {":", "::"}
                    and p.tokens[j-1].end_offset != t.offset):
                end = j
                break
            depth += 1
        elif t.raw == ")":
            depth -= 1
        elif t.raw == "[" or (depth and t.type == T.IDENT
                              and (t.value in _DRC_MODIFIERS or t.value in p._segmenter.config.modifier_starters)
                              and (previous.type in NAME_PART_TYPES or previous.raw == ")")):
            _issue(p, j, "Expected a numeric expression in DFM ASSERT", i)
        elif (j > i and t.type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
              and _reserved(p, j)):
            _issue(p, i, "Expected a numeric expression in DFM ASSERT")
        previous = t
    if end == name_end and p.tokens[i].type == T.IDENT:
        return _name(p, i, end)
    try:
        if split_sign:
            # A sign can continue onto a group, not just a bare number.
            p.pos = i
            value = p._parse_expression(35, stop_on_newline=False, context="scalar")
        else:
            value = mf.argument(p, _NUM_KEYS, "DFM ASSERT NUMBER", "a numeric expression", numeric=True)
    except ParseError as error:
        # A balanced group can still fail in the expression parser.
        error.recovery_end = error.recovery_limit = _recovery_end(p, p._next_non_newline_index(end))
        raise
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    first = p._next_non_newline_index()
    if not mf.head(p, first, _FORMS) or mf.next_field_infix(p, first):
        _issue(p, first, "Expected LAYERS, NUMBER or SCOPE in DFM ASSERT")
    form = p.tokens[first].value
    p.pos = first + 1
    i = p._next_non_newline_index()
    args = []
    if form == "SCOPE":
        if not mf.head(p, i, _SCOPE) or mf.next_field_infix(p, i):
            _issue(p, i, "Expected GLOBAL or LOCAL in DFM ASSERT SCOPE")
        args.append(_flag(p, i))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after DFM ASSERT SCOPE")
    else:
        if p.tokens[i].raw == "[":
            args.append(_restrictions(p, i, _LAYERS if form == "LAYERS" else _NUMBER))
            i = p._next_non_newline_index()
        # Only the first number is required. Later inputs may start an infix operation.
        if _boundary(p, i, field=form == "NUMBER"):
            _issue(p, i, "Missing operand in DFM ASSERT " + form)
        while True:
            tail = _name_end(p, i)
            if p.tokens[i].type in {T.IDENT, T.STRING} and p.tokens[tail].raw in {":", "::"}:
                _issue(p, tail, "Incomplete qualified name")
            if form == "LAYERS":
                if (p.tokens[i].type not in {T.IDENT, T.STRING}
                        or mf.head(p, i, _FORMS) or mf.head(p, i, _LAYERS)):
                    _issue(p, i, "Expected a layer name in DFM ASSERT LAYERS")
                args.append(_name(p, i, tail))
            else:
                args.append(_number(p, i, tail))
            i = p._next_non_newline_index()
            if _boundary(p, i):
                break
    option = p._finish_node(ast.GeometryOption(form, args), first)
    return ast.Directive(words, [option], **p._loc(start))


def _parts(node):
    option, = node.arguments
    args = option.arguments
    if isinstance(args[0], ast.BracketExpr):
        return option.kind, {flag.kind for flag in args[0].items}, args[1:]
    return option.kind, set(), args


def fields(node):
    form, _, args = _parts(node)
    role = {"LAYERS": "layer", "NUMBER": "scalar", "SCOPE": "literal"}[form]
    for arg in args:
        yield role, arg


def _text(arg):
    return arg.name if isinstance(arg, ast.LayerRef) else arg.value


def _validate_layer(v, scope, flags, arg):
    name = _text(arg)
    if not name:
        v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", arg)
        return
    v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
    kind = layer_type(v, scope, arg) if flags else None
    if kind and ("EDGE" in flags and kind != "edge" or "ERROR" in flags and kind != "error"
                 or "ORIGINAL" in flags and kind != "original"
                 or "POLYGON" in flags and kind not in {"original", "polygon"}):
        v.error(_CODE + "layer", "Layer does not meet DFM ASSERT restrictions", arg)


def _assertions_only(macro):
    # Other statements can introduce names or connectivity during expansion.
    return (bool(macro.body) and all(isinstance(s, ast.Directive) and tuple(s.keywords) in HEADS
                                     for s in macro.body)
            and distinct_params(macro))


def _call_operands(macro, bindings):
    # Layer names bind directly. Numeric expressions keep their original structure.
    for stmt in macro.body:
        form, flags, args = _parts(stmt)
        for arg in args:
            if form == "NUMBER":
                yield form, flags, arg
            elif form == "LAYERS" and (actual := bindings.actual(arg)) is not None:
                yield form, flags, actual


def _check_number(v, scope, flags, expr, x, lookup, site):
    if x is None:
        return
    guards = v.symbol_table.guards
    scale = v.database_units.at(guards.resolve(scope.branch_path)) if "GRID" in flags and v.database_units else None
    if ("POSITIVE" in flags and x <= 0 or "NONNEGATIVE" in flags and x < 0
            or "NONZERO" in flags and x == 0
            or "INTEGER" in flags and (not x.is_integer() or not integral_operand(expr, lookup))
            or "GRID" in flags and off_database_grid(x, scale, expr, site)):
        v.error(_CODE + "number", "Number does not meet DFM ASSERT restrictions", site)


def _numeric_actual(v, scope, actual, lookup):
    if isinstance(actual, ast.StringLiteral):
        v.error(_CODE + "number", "Expected a numeric argument for DFM ASSERT NUMBER", actual)
        return None
    expr = actual if isinstance(actual, ast.LayerRef) else numeric_argument(actual)
    if expr is None:
        return None  # The ordinary macro argument check owns malformed expressions.
    v._validate_value(expr, scope, context="scalar")
    x = constant_number(expr, lookup=lookup, on_error=v.error, require_finite=True)
    if x is not None and x.is_integer() and not integral_operand(expr, lookup):
        return RoundedFraction(x)
    return x


def validate_call(v, macro, call, scope):
    if not _assertions_only(macro):
        return ()
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    bindings = DirectBindings(macro, call, lookup)

    def read(actual):
        return _numeric_actual(v, scope, actual, lookup)

    for form, flags, arg in _call_operands(macro, bindings):
        if form == "LAYERS":
            if isinstance(arg, (ast.LayerRef, ast.StringLiteral)):
                _validate_layer(v, scope, flags, arg)
            elif numeric_argument(arg) is not None:
                v.error(_CODE + "layer", "Expected a layer name for DFM ASSERT LAYERS", arg)
        else:
            x, site = bindings.number(arg, read, v.error)
            _check_number(v, scope, flags, arg, x, bindings.lookup, site)
    return bindings.values.keys()


def validate(v, node, scope):
    form, flags, args = _parts(node)
    if form == "LAYERS":
        for arg in args:
            _validate_layer(v, scope, flags, arg)
    elif form == "NUMBER":
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        for arg in args:
            v._validate_value(arg, scope, context="scalar")
            x = constant_number(arg, lookup=lookup, on_error=v.error, require_finite=True)
            _check_number(v, scope, flags, arg, x, lookup, arg)


def _rows(statements, guards):
    for node, region, certain in configuration_rows(statements, guards):
        if not certain:
            continue
        if isinstance(node, ast.RuleCheckBlock):
            for child, owner, known in configuration_rows(node.body, guards, region):
                if known:
                    yield child, owner, node
        else:
            yield node, region, None


def finish(v, statements):
    # Definition scope differs from assertion scope. Do not infer a calling
    # environment from the location of a macro definition.
    guards = v.symbol_table.guards
    uses = []
    requirements = {}
    templates = {}
    needs_nodal = False
    for node, region, rule in _rows(statements, guards):
        if isinstance(node, ast.DMacro) and rule is None:
            key = ascii_name_key(node.name)
            if region is guards.root and key not in templates and _assertions_only(node):
                templates[key] = node
                needs_nodal |= any("NODAL" in _parts(stmt)[1] for stmt in node.body)
            else:
                templates[key] = None
            # Only unconditional, literal requirements apply at a direct call.
            for stmt in node.body:
                if isinstance(stmt, ast.Directive) and tuple(stmt.keywords) in HEADS and stmt.arguments[0].kind == "SCOPE":
                    local = stmt.arguments[0].arguments[0].kind == "LOCAL"
                    requirements.setdefault((ascii_name_key(node.name), local), set()).add(region)
            continue
        if not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        form, flags, args = _parts(node)
        if form == "SCOPE":
            if (args[0].kind == "LOCAL") != (rule is not None):
                v.error(_CODE + "scope", "Calling scope does not meet DFM ASSERT", args[0])
        elif form == "LAYERS" and flags & {"LOCAL", "GLOBAL", "NODAL"}:
            for arg in args:
                if key := layer_name_key(_text(arg)):
                    uses.append((key, arg, flags, region, rule))
    if not uses and not requirements and not any(templates.values()):
        return

    definitions = {}
    variables = {}
    layers = ConnectivityLayers(guards.root) if needs_nodal or any("NODAL" in u[2] for u in uses) else None
    connections, opaque = [], set()

    def remember_number(actual):
        if isinstance(actual, (ast.LayerRef, ast.MacroNumericArgument)):
            for ref in actual.walk():
                if isinstance(ref, ast.LayerRef) and (key := layer_name_key(ref.name)):
                    uses.append((key, ref, None, region, rule))

    for node, region, rule in _rows(statements, guards):
        if isinstance(node, ast.MacroCall) and node.kind == "CMACRO":
            name = ascii_name_key(node.name)
            conflict = requirements.get((name, rule is None), ())
            if coverage(conflict, region) == 2:
                v.error(_CODE + "scope", "Calling scope does not meet DFM ASSERT", node)
            macro = templates.get(name)
            if macro is not None and len(node.arguments) == len(macro.params):
                bindings = DirectBindings(macro, node)
                for form, flags, arg in _call_operands(macro, bindings):
                    if form == "NUMBER":
                        bindings.inputs(arg, remember_number)
                    elif (isinstance(arg, (ast.LayerRef, ast.StringLiteral))
                            and flags & {"LOCAL", "GLOBAL", "NODAL"} and (key := layer_name_key(_text(arg)))):
                        uses.append((key, arg, flags, region, rule))
                continue
        if isinstance(node, ast.VariableDef):
            variables.setdefault(layer_name_key(node.name), set()).add(region)
        elif isinstance(node, (ast.LayerDef, ast.LayerAssignment)):
            key = layer_name_key(node.name)
            owners = definitions.setdefault((key, rule), (set(), set()))
            owners[isinstance(node, ast.LayerAssignment)].add(region)
            if layers and not rule:
                if isinstance(node, ast.LayerDef):
                    layers.alias(node, region)
                else:
                    layers.copies.assignment(node, region)
        elif layers and isinstance(node, ast.Connect):
            connections.append((node, region))
        elif layers and isinstance(node, (ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript, ast.ErrorNode)):
            opaque.add(region)
    if layers:
        # All inputs, including via layers and both sides of SCONNECT, participate.
        for node, region in connections:
            for i, value in enumerate((*node.layers, node.via_layer)):
                if value is None:
                    continue
                site = node.layer_site(i) if i < len(node.layers) else node.via_site()
                key = connect_layer_key(value, site)
                if key is None:
                    opaque.add(region)
                else:
                    layers.participants[1].setdefault(layers.find(key), set()).add(region)
        layers.prepare(opaque)

    for key, arg, flags, region, rule in uses:
        local = definitions.get((key, rule)) if rule else None
        if local and not any(coverage(paths, region) for paths in local):
            local = None
        original, derived = local or definitions.get((key, None), ((), ()))
        if coverage(original, region) == 2:
            origin = "ORIGINAL"
        elif coverage(derived, region) == 2:
            origin = "LOCAL" if local else "GLOBAL"
        else:
            continue
        if flags is None:
            # A numeric variable can share a name with a layer. Only reject a
            # definite layer when no visible variable could supply the value.
            if not coverage(variables.get(key, ()), region):
                v.error(_CODE + "number", "Expected a numeric argument for DFM ASSERT NUMBER", arg)
            continue
        if flags & (_SCOPE - {origin}):
            v.error(_CODE + "layer_scope", "Expected a derived layer in the specified scope", arg)
        if "NODAL" in flags and not layers.status(layers.find(key), region, upper=True):
            v.error(_CODE + "nodal", "Expected a connectivity layer", arg)
