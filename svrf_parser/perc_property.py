"""Literal PERC device properties and optional numeric tolerances."""

from . import ast
from .exceptions import ParseError
from .lvs_consistency import ComparisonRules
from .lvs_netlist_property import _boundary as _literal_boundary, _name as _literal_name, _name_end, _postfix_measure
from .measurement_fields import argument, atom_end, head
from .name_syntax import NAME_PART_TYPES, SpelledName, ascii_name_key as fold
from .preprocessor_guards import compatible, configuration_rows, coverage, coverage_excluding
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PERC", "PROPERTY")}
_KEYS = {"STRING", "TOLERANCE"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    if _literal_boundary(p, i):
        return True
    # A postfix measurement can wrap between its input and its bound operator.
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
    elif p.tokens[i].raw == "(":
        end = atom_end(p, i)
    else:
        return False
    if end is None or p.tokens[end].type != T.NEWLINE:
        return False
    op = p._next_non_newline_index(end)
    if head(p, op, {"NOT"}):
        op = p._next_non_newline_index(op + 1)
    return _postfix_measure(p, op)


def _key(p, i):
    # Literal and scalar qualifiers may start on the following line.
    if head(p, i, _KEYS) and p.tokens[p._next_non_newline_index(i + 1)].raw not in {":", "::"}:
        return p.tokens[i].value
    return None


def _value(p):
    start = p._next_non_newline_index()
    value = argument(p, _KEYS if _key(p, start) else (), "Property tolerance", "a number", numeric=True)
    if not isinstance(value, ast.NumberLiteral):
        previous = None
        for i in range(start, p.pos):
            token = p.tokens[i]
            if token.type == T.NEWLINE:
                continue
            if token.raw == "[" or token.type == T.STRING and previous not in {":", "::"}:
                p._field_error("Expected a numeric tolerance", i)
            previous = token.raw
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _recovery_end(p, i):
    i = p._next_non_newline_index(i)
    while not _boundary(p, i):
        if p.tokens[i].raw == "[":
            i = p._segmenter.closing_bracket(i) or i
        i = p._next_non_newline_index(i + 1)
    return i


def _issue(p, i, message):
    t = p.tokens[i]
    end = _recovery_end(p, i)
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, label, *, enclosed=False):
    try:
        return _literal_name(p, i, label, enclosed=enclosed)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = _recovery_end(p, i)
        raise


def _tolerances(p, opening):
    close = p._segmenter.closing_bracket(opening)
    if close is None:
        _issue(p, opening, "Unclosed PERC PROPERTY tolerance block")
    try:
        start = p._next_non_newline_index(opening + 1)
        if _key(p, start) != "TOLERANCE":
            p._field_error("Expected TOLERANCE after '['", start)
        p.pos = start + 1
        pairs = []
        while True:
            i = p._next_non_newline_index()
            if i == close and pairs:
                break
            if _key(p, i):
                p._field_error("Expected a tolerance property name", i)
            pairs.append(_literal_name(p, i, "a tolerance property name"))
            pairs.append(_value(p))
    except ParseError as error:
        # A bad pair must not expose the remaining bracket contents as statements.
        error.recovery_end = error.recovery_limit = _recovery_end(p, close + 1)
        raise
    option = p._finish_node(ast.GeometryOption("TOLERANCE", pairs), start)
    p.pos = close + 1
    return p._finish_node(ast.BracketExpr([option]), opening)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if _key(p, i) == "STRING" and not _boundary(p, i):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("STRING", []), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        if _key(p, i):
            _issue(p, i, "Expected a device component type")
        component = _name(p, i, "a device component type")
        model = None
        opening = p._next_non_newline_index()
        if p.tokens[opening].raw == "(" and not _boundary(p, opening):
            p.pos = opening + 1
            model = _name(p, p._next_non_newline_index(), "a component subtype", enclosed=True)
            if not p._take_field_token(T.SYMBOL, ")"):
                _issue(p, p._next_non_newline_index(), "Expected ')' after a component subtype")
        args.append(p._finish_node(ast.DeviceSelector(component, model), i))
        while not _boundary(p, i := p._next_non_newline_index()):
            if p.tokens[i].raw == "[":
                args.append(_tolerances(p, i))
                i = p._next_non_newline_index()
                if not _boundary(p, i):
                    _issue(p, i, "Unexpected field after PERC PROPERTY tolerances")
                break
            if _key(p, i):
                _issue(p, i, "Unexpected keyword in PERC PROPERTY")
            args.append(_name(p, i, "a device property name"))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        if isinstance(field, ast.BracketExpr):
            for i, value in enumerate(field.items[0].arguments):
                yield ("scalar" if i % 2 else "literal"), value
        else:
            yield "literal", field


def _text(name):
    return name.value if isinstance(name, ast.StringLiteral) else name.name


def _selector_index(args):
    return 1 if args and isinstance(args[0], ast.GeometryOption) else 0


def _property(v, name, seen):
    key = fold(_text(name))
    if not key:
        v.error(_INVALID, "Expected a nonempty property name", name)
    elif key in seen:
        v.error("semantic.perc.duplicate_property", "Repeated property name", name)
    seen.add(key)


def validate(v, node, scope):
    args = node.arguments
    first = _selector_index(args)
    if len(args) < first + 2:
        v.error("semantic.directive.missing_argument", "Expected a device and at least one property", node)
        return
    selector = args[first]
    for name in (selector.component_type, selector.component_subtype):
        if name and not _text(name):
            v.error(_INVALID, "Expected a nonempty device name", name)
    block = args[-1] if isinstance(args[-1], ast.BracketExpr) else None
    seen = set()
    end = len(args) - 1 if block else len(args)
    for i in range(first + 1, end):
        _property(v, args[i], seen)
    if not block:
        return
    if first:
        v.error(_INVALID, "STRING properties cannot have tolerances", block)
        return
    # A tolerance may target a default device property without listing it first.
    seen.clear()
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    pairs = iter(block.items[0].arguments)
    for name in pairs:
        value = next(pairs)
        _property(v, name, seen)
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        if x is not None and x <= 0:
            v.error(_INVALID, "Property tolerance must be positive", value)


def _numeric_input(node):
    if not isinstance(node, ast.VariableDef):
        return False
    if node.environment:
        return True
    if len(node.values) != 1:
        return False
    value, = node.values
    return not isinstance(value, ast.StringLiteral) and (
        not isinstance(value, ast.NumberLiteral) or constant_number(value) is not None)


def _check_inputs(v, block, inputs, region):
    for value in block.items[0].arguments[1::2]:
        for ref in value.walk():
            if not isinstance(ref, ast.LayerRef):
                continue
            rows = inputs.get(ref.name.upper())
            if rows:
                invalid, possible = rows
                if not any(compatible(r, region) for r in possible) and coverage(invalid, region) == 2:
                    v.error(_INVALID, "Expected a numeric tolerance", ref)


def finish(v, statements):
    guards = v.symbol_table.guards
    cases = (v.comparison_rules or ComparisonRules(statements, guards)).cases
    previous, inputs = {}, {}
    watched = v.expression_contexts.scalar_bound_names if v.expression_contexts else None
    for node, region, certain in configuration_rows(statements, guards):
        if isinstance(node, (ast.VariableDef, ast.LayerDef, ast.LayerAssignment)):
            key = node.name.upper()
            if watched is not None and key not in watched:
                continue
            invalid, possible = inputs.setdefault(key, (set(), set()))
            (possible if not certain or _numeric_input(node) else invalid).add(region)
            continue
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        args = node.arguments
        first = _selector_index(args)
        if len(args) < first + 2 or first and isinstance(args[-1], ast.BracketExpr):
            continue
        if isinstance(args[-1], ast.BracketExpr):
            _check_inputs(v, args[-1], inputs, region)
        selector = args[first]
        name = _text(selector.component_type)
        model = _text(selector.component_subtype) if selector.component_subtype else ""
        if not name or selector.component_subtype and not model:
            continue
        # A subtype overrides the default; numeric and string lists are independent.
        owners = previous.setdefault((fold(name), fold(model), first), {})
        spelling = (name if cases["TYPES"] else "", model if cases["SUBTYPES"] else "")
        level = 0
        for (old, other), paths in owners.items():
            excluded = cases["TYPES"] if spelling[0] != old else set()
            if spelling[1] != other:
                excluded = excluded | cases["SUBTYPES"]
            level = max(level, coverage_excluding(paths, excluded, region))
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.perc.duplicate_selector", "Repeated PERC PROPERTY device selector", selector)
        owners.setdefault(spelling, set()).add(region)
