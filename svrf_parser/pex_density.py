"""Per-layer density settings and weighted PEX windows."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, ascii_name_key, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage
from .numeric_expression import ABOVE_ONE, unit_sides
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "DENSITY")}
_SELECTORS = {"ACTUAL", "CONTEXT", "ESTIMATE", "MODE", "WINDOW"}
_MODES = {"TRUNCATE", "BACKUP", "WRAP", "CONTEXT"}
_SWITCHES = {"YES", "NO"}
_KEYS = _SELECTORS | _MODES | _SWITCHES | {"STEP", "CENTER"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _error(p, i, message):
    # Keep malformed continuations together, but leave the next definition intact.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in {T.IDENT, T.STRING}:
        j = p._next_non_newline_index(i + 1)
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _error(p, j, "Expected a qualified name")
            j = p._next_non_newline_index(j + 2)
    return i


def _key(p, i):
    if head(p, i, _KEYS) and not next_field_infix(p, i):
        return p.tokens[i].value
    return None


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _scalar(p, *, positional=False):
    i = _peek(p)
    end = scalar_end(p, i, _reserved)
    # Pratt may continue onto an operator-led line. Guard its RHS as well.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _error(p, i, "Expected a numeric density parameter")
    if p.tokens[i].type == T.IDENT and end > i + 1 and end == atom_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _error(p, i, "Expected a numeric density parameter")
    # In a coordinate list, a sign starts the next value. Group sums explicitly.
    value = argument(p, _KEYS, "PEX DENSITY", "a numeric parameter", numeric=True, bp=36 if positional else 35)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _choice(p, choices):
    i = _peek(p)
    key = _key(p, i)
    if key not in choices:
        _error(p, i, "Expected a density mode" if choices == _MODES else "Expected YES or NO")
    p.pos = i + 1
    args = []
    if key == "CONTEXT" and _key(p, j := _peek(p)) == "CENTER":
        p.pos = j + 1
        args.append(p._finish_node(ast.GeometryOption("CENTER", []), j))
    return p._finish_node(ast.GeometryOption(key, args), i)


def _window(p, i):
    p.pos = i + 1
    args = [_scalar(p, positional=True)]
    j = _peek(p)
    while len(args) < 3 and not _key(p, j) and not _boundary(p, j):
        args.append(_scalar(p, positional=True))
        j = _peek(p)
    if _key(p, j) == "STEP":
        p.pos = j + 1
        step = [_scalar(p, positional=True), _scalar(p, positional=True)]
        args.append(p._finish_node(ast.GeometryOption("STEP", step), j))
        j = _peek(p)
    if _key(p, j) in _MODES:
        args.append(_choice(p, _MODES))
    return p._finish_node(ast.GeometryOption("WINDOW", args), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    if _key(p, i) != "MODE":
        if p.tokens[i].type not in {T.IDENT, T.STRING} or _key(p, i) or _boundary(p, i):
            _error(p, i, "Expected an LVS layer name or MODE")
        args.append(_name(p, i, atom_end(p, i)))
        i = _peek(p)
    key = _key(p, i)
    if key not in _SELECTORS:
        _error(p, i, "Expected a PEX DENSITY selector")
    if key == "WINDOW":
        while _key(p, i) == "WINDOW":
            args.append(_window(p, i))
            i = _peek(p)
    else:
        p.pos = i + 1
        if key == "ACTUAL":
            value = _choice(p, _SWITCHES)
        elif key == "MODE":
            value = _choice(p, _MODES)
        else:
            value = _scalar(p)
        args.append(p._finish_node(ast.GeometryOption(key, [value]), i))
        i = _peek(p)
    if not _boundary(p, i):
        _error(p, i, "Unexpected field in PEX DENSITY")
    return ast.Directive(words, args, **p._loc(start))


def _scalars(option):
    for i, child in enumerate(option.arguments):
        if isinstance(child, ast.GeometryOption):
            if child.kind == "STEP":
                yield from _scalars(child)
        else:
            yield ("WEIGHT" if option.kind == "WINDOW" and i == 2 else option.kind), child


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            for _, value in _scalars(arg):
                yield "scalar", value
        else:
            yield "layer", arg


def _layer_name(layer):
    return layer.name if isinstance(layer, ast.LayerRef) else layer.value


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            name = _layer_name(arg)
            if name:
                v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            else:
                v.error(_INVALID, "Expected a nonempty LVS layer name", arg)
            continue
        if arg.kind == "WINDOW" and len(node.arguments) > 2 and (
                len(arg.arguments) < 3 or isinstance(arg.arguments[2], ast.GeometryOption)):
            v.error("semantic.directive.argument_shape", "Repeated windows need both dimensions and a weight", arg)
        for role, value in _scalars(arg):
            v._validate_value(value, scope, context="scalar")
            bounded = role in {"ESTIMATE", "WEIGHT", "CONTEXT"}
            x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=bounded)
            if x is None:
                continue
            above = x > 1 or (bounded and x == 1 and unit_sides(value, lookup) == ABOVE_ONE)
            if role in {"ESTIMATE", "WEIGHT"}:
                if x < 0 or above:
                    v.error(_INVALID, "Expected a fraction from 0 to 1", value)
            elif role == "CONTEXT":
                if x <= 0 or above:
                    v.error(_INVALID, "Expected a positive density no greater than 1", value)
            elif x <= 0:
                v.error(_INVALID, "Expected a positive window dimension or step", value)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        if node.arguments[-1].kind != "ACTUAL":
            continue
        name = _layer_name(node.arguments[0])
        if not name:
            continue
        paths = seen.setdefault(ascii_name_key(name), set())
        level = coverage(paths, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex.duplicate_density_actual", "Repeated PEX DENSITY ACTUAL for this layer", node)
        paths.add(region)
