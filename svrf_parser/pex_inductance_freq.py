"""Global and net-specific inductance frequency and switching time settings."""

from . import ast
from .exceptions import ParseError
from .layout_inputs import SOURCE_PATH, SOURCE_PRIMARY
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


INDUCTANCE = ("PEX", "INDUCTANCE")
SWITCH_TIME = INDUCTANCE + ("SWITCH", "TIME")
HEADS = {INDUCTANCE, SWITCH_TIME}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_KEYS = _NAMES | {"MAXIMUM", "FREQUENCY", "SWITCH", "TIME"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad(p, i, message):
    # Keep wrapped clauses and bracket contents with the error, not the next definition.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    # Definition lookahead otherwise joins a dangling qualifier to the next row.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _bad(p, j, "Expected a qualified name in PEX INDUCTANCE")
            j += 2
    return i


def _key(p, i):
    if head(p, i, _KEYS) and p._compact_field_end(i) == i + 1 and not next_field_infix(p, i):
        return p.tokens[i].value
    return None


def _net(p, i):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES or _key(p, i) or _boundary(p, i):
        _bad(p, i, "Expected a net name in PEX INDUCTANCE")
    end = atom_end(p, i)
    if end is None:
        _bad(p, i, "Expected a qualified net name")
    if t.type == T.STRING and end == i + 1:
        p.pos = end
        name = ast.StringLiteral(t.value)
    else:
        p.pos = max(end, p._compact_field_end(i))
        name = ast.TraceName("".join(k.raw for k in p.tokens[i:p.pos] if k.type != T.NEWLINE))
    return p._finish_node(name, i)


def _flag(p, i, key):
    p.pos = i + 1
    if key == "SWITCH":
        j = _peek(p)
        if _key(p, j) != "TIME":
            _bad(p, j, "Expected TIME after SWITCH")
        p.pos = j + 1
        key = "SWITCH TIME"
    return p._finish_node(ast.GeometryOption(key, []), i)


def _prefix(p, args, i):
    key = _key(p, i)
    if key not in {"MAXIMUM", "FREQUENCY"}:
        if key in _NAMES:
            args.append(_flag(p, i, key))
            i = _peek(p)
        args.append(_net(p, i))
        i = _peek(p)
        key = _key(p, i)
    if key == "MAXIMUM":
        args.append(_flag(p, i, key))
        i = _peek(p)
        key = _key(p, i)
        if key != "FREQUENCY":
            _bad(p, i, "Expected FREQUENCY after MAXIMUM")
    elif key not in {"FREQUENCY", "SWITCH"}:
        _bad(p, i, "Expected FREQUENCY or SWITCH TIME in PEX INDUCTANCE")
    args.append(_flag(p, i, key))


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    # Leave the cursor on TIME when it starts the following definition.
    if tuple(words) == SWITCH_TIME and p._field_definition(end - 1):
        p.pos = end - 1
        _bad(p, p.pos, "Expected TIME after SWITCH")
    p.pos = end
    args = []
    i = _peek(p)
    if tuple(words) == INDUCTANCE:
        _prefix(p, args, i)
        i = _peek(p)
    elif _boundary(p, i):
        # The exact SWITCH TIME head has a dictionary minimum.
        return ast.Directive(words, args, **p._loc(start))

    command = " ".join(words)
    end = scalar_end(p, i, _reserved)
    if end is None:
        _bad(p, i, command + " requires a numeric value")
    # Grouping cannot turn a reserved word or a string into a scalar.
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _bad(p, i, command + " requires a numeric value")
    args.append(argument(p, _KEYS, command, "a numeric value", numeric=True))
    i = _peek(p)
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "PEX INDUCTANCE SWITCH TIME requires a value", node)
        return
    for field in node.arguments[:-1]:
        if isinstance(field, ast.StringLiteral) and not field.value:
            v.error(_INVALID, "Expected a nonempty net name", field)
    value = node.arguments[-1]
    v._validate_value(value, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    x = constant_number(value, lookup=lookup, on_error=v.error)
    if x is not None and x <= 0:
        v.error(_INVALID, "Expected a positive frequency or switch time", value)


def finish(v, statements):
    # Source settings can follow the net request or occur in different branches.
    inputs = {SOURCE_PATH: set(), SOURCE_PRIMARY: set()}
    requests = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words in inputs and certain:
            inputs[words].add(region)
        elif words == INDUCTANCE and isinstance(node.arguments[0], ast.GeometryOption):
            if node.arguments[0].kind == "SOURCENAMES":
                requests.append((node.arguments[0], region, certain))
    for site, region, certain in requests:
        level = min(coverage(paths, region) for paths in inputs.values())
        if level < 2:
            report = v.error if certain and not level else v.warning
            report("semantic.pex.inductance_source", "SOURCENAMES requires SOURCE PATH and SOURCE PRIMARY", site)
