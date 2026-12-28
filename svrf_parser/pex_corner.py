"""Foundry and custom process corners, xACT corner selection and exterior density."""

from . import ast, pex_temperature
from .exceptions import ParseError
from .numeric_expression import ABOVE_ONE, unit_sides
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .preprocessor_guards import compatible, configuration_rows, coverage
from .tokens import TokenType as T

FOUNDRY = ("PEX", "CORNER")
CUSTOM = ("PEX", "CORNER", "CUSTOM")
XACT = ("PEX", "XACT", "CORNER")
OUTSIDE = ("PEX", "DENSITY", "OUTSIDE")
HEADS = {FOUNDRY, CUSTOM, XACT, OUTSIDE}
_XACT_KEYS = {"DP", "TEMPERATURE"}

_PARAMETERS = {"THICKNESS", "WIDTH", "DIELECTRIC_CONSTANT", "N1", "N2", "RSH", "RHO"}
_MODES = {"DELTA", "PERCENT"}
_KEYS = _PARAMETERS | _MODES | {"REFERENCE", "VARIATION", "PROFILE"}
_INVALID = "semantic.directive.invalid_value"
_SHAPE = "semantic.directive.argument_shape"


def _bare(p, i):
    return atom_end(p, i) == i + 1 and p._compact_field_end(i) == i + 1


def _key(p, i, keys=_KEYS):
    if head(p, i, keys) and _bare(p, i) and not next_field_infix(p, i, keys):
        return p.tokens[i].value
    return None


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i, _KEYS)
            or t.type == T.IDENT and p._field_starts_statement(i) and _bare(p, i))


def _issue(p, i, message):
    # Claim malformed clause continuations, not a following definition or command.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close + 1
                continue
        if p.tokens[end].type == T.NEWLINE:
            following = p._next_non_newline_index(end)
            if not _key(p, following):
                break
            end = following
        end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _names(p, label, limit=None, keys=_KEYS):
    fields = []
    while len(fields) != limit:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type not in {T.IDENT, T.STRING, T.NUMBER} or _key(p, i, keys) or _boundary(p, i):
            break
        end = atom_end(p, i)
        if end is None:
            _issue(p, i, "Expected " + label)
        if t.type == T.STRING and end == i + 1:
            p.pos = i + 1
            name = ast.StringLiteral(t.value)
        else:
            p.pos = max(end, p._compact_field_end(i))
            name = ast.TraceName("".join(k.raw for k in p.tokens[i:p.pos] if k.type != T.NEWLINE))
        fields.append(p._finish_node(name, i))
    if not fields:
        _issue(p, i, "Expected " + label)
    return fields


def _number(p, label):
    # Each sign starts a new field. Option printers group negative literals.
    start = p._next_non_newline_index()
    grouped = p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or _boundary(p, j):
        _issue(p, i, label + " requires a number")
    value = p.tokens[j].value
    p.pos = j + 1
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after " + label)
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), start)


def _parameter(p, start, key):
    p.pos = start + 1
    fields = []
    i = p._next_non_newline_index()
    if _key(p, i) == "PROFILE":
        p.pos = i + 1
        profile = _names(p, "a profile name", 1)
        fields.append(p._finish_node(ast.GeometryOption("PROFILE", profile), i))
        i = p._next_non_newline_index()
    mode = _key(p, i)
    if mode not in _MODES:
        _issue(p, i, "Expected DELTA or PERCENT after " + key)
    p.pos = i + 1
    values = [_number(p, mode)]
    while True:
        j = p._next_non_newline_index()
        t = p.tokens[j]
        if (t.type != T.NUMBER and t.raw not in {"+", "-", "("}) or _boundary(p, j):
            break
        values.append(_number(p, mode))
    fields.append(p._finish_node(ast.GeometryOption(mode, values), i))
    return p._finish_node(ast.GeometryOption(key, fields), start)


def _custom(p):
    args = _names(p, "a custom corner name")
    i = p._next_non_newline_index()
    if _key(p, i) == "REFERENCE":
        p.pos = i + 1
        bases = _names(p, "a reference corner")
        args.append(p._finish_node(ast.GeometryOption("REFERENCE", bases), i))
        i = p._next_non_newline_index()
    if _key(p, i) != "VARIATION":
        _issue(p, i, "Expected VARIATION in PEX CORNER CUSTOM")
    while _key(p, i) == "VARIATION":
        p.pos = i + 1
        fields = _names(p, "a variation layer", 2)
        j = p._next_non_newline_index()
        key = _key(p, j)
        if key not in _PARAMETERS:
            _issue(p, j, "Expected a variation parameter")
        while key in _PARAMETERS:
            fields.append(_parameter(p, j, key))
            j = p._next_non_newline_index()
            key = _key(p, j)
        args.append(p._finish_node(ast.GeometryOption("VARIATION", fields), i))
        i = j
    return args


def _xact(p):
    args = _names(p, "a process corner name", 1, _XACT_KEYS)
    i = p._next_non_newline_index()
    if _key(p, i, _XACT_KEYS) == "DP":
        p.pos = i + 1
        names = _names(p, "a DP corner name", keys=_XACT_KEYS)
        args.append(p._finish_node(ast.GeometryOption("DP", names), i))
        i = p._next_non_newline_index()
    if _key(p, i, _XACT_KEYS) == "TEMPERATURE":
        p.pos = i + 1
        values = pex_temperature.corner_temperatures(p)
        args.append(p._finish_node(ast.GeometryOption("TEMPERATURE", values), i))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    i = p._next_non_newline_index()
    if p.tokens[i].type == T.EOF:
        args = []  # Keep the dictionary's missing-argument diagnostic.
    else:
        kind = tuple(words)
        if kind == FOUNDRY:
            args = _names(p, "a foundry corner name", keys=())
        elif kind == XACT:
            args = _xact(p)
        else:
            args = _custom(p) if kind == CUSTOM else [_number(p, command)]
        i = p._next_non_newline_index()
        if p.tokens[i].raw == "[":
            p.pos = i
            reject_bracket_field(p, command)
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field in " + command)
    return ast.Directive(words, args, **p._loc(start))


def _name(v, field):
    if isinstance(field, ast.TraceName):
        return field.name
    if not field.value:
        v.error(_INVALID, "Expected a nonempty name", field)
    return field.value


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption) and arg.kind == "TEMPERATURE":
            for value in arg.arguments:
                yield "scalar", value
        else:
            yield "literal", arg


def validate(v, node, scope):
    args = node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    if tuple(node.keywords) == OUTSIDE:
        if not 0 < args[0].value <= 1 or (args[0].value == 1 and unit_sides(args[0]) == ABOVE_ONE):
            v.error(_INVALID, "Expected a positive density no greater than 1", args[0])
        return
    if tuple(node.keywords) == FOUNDRY:
        names = set()
        for i, arg in enumerate(args):
            name = _name(v, arg)
            if not name:
                continue
            if not (name[0].isascii() and name[0].isalnum()):
                v.error(_INVALID, "A process corner must start with a letter or digit", arg)
            elif not i and name != "typical":
                v.error("semantic.pex.first_corner", "The first calibrated corner must be typical", arg)
            if name in names:
                v.error("semantic.pex.duplicate_corner", "Repeated process corner name", arg)
            names.add(name)
        return
    if tuple(node.keywords) == XACT:
        _name(v, args[0])
        for arg in args[1:]:
            if arg.kind == "DP":
                for field in arg.arguments:
                    _name(v, field)
                if len(arg.arguments) > 3:
                    v.warning("semantic.pex.dp_corner_limit", "Only the first three DP corners are used", arg.arguments[3])
            else:
                pex_temperature.validate_values(v, arg.arguments, scope)
        return

    corners = []
    for arg in args:
        if not isinstance(arg, ast.GeometryOption):
            corners.append(_name(v, arg))
        elif arg.kind == "REFERENCE":
            bases = {_name(v, field) for field in arg.arguments}
            if len(arg.arguments) != len(corners):
                v.error(_SHAPE, "Expected one reference per custom corner", arg)
            for i, name in enumerate(corners):
                if name and name in bases:
                    v.error(_INVALID, "Custom corner conflicts with a reference corner", args[i])
        else:
            for field in arg.arguments:
                if not isinstance(field, ast.GeometryOption):
                    _name(v, field)
                    continue
                if len(field.arguments) == 2:
                    profile = field.arguments[0]
                    _name(v, profile.arguments[0])
                    if field.kind != "DIELECTRIC_CONSTANT":
                        v.warning(_SHAPE, "PROFILE only applies to DIELECTRIC_CONSTANT", profile)
                adjustment = field.arguments[-1]
                if len(adjustment.arguments) != len(corners):
                    v.error(_SHAPE, "Expected one adjustment per custom corner", adjustment)


def finish(v, statements):
    # Do not assume that an isolated xACT or custom statement contains its
    # calibration deck. A reference can also precede a foundry declaration.
    declared, foundry, custom, uses = set(), {}, {}, []
    for node, owner, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        kind = tuple(node.keywords)
        if kind not in {FOUNDRY, CUSTOM, XACT}:
            continue
        if kind == FOUNDRY:
            declared.add(owner)
        for arg in node.arguments:
            if isinstance(arg, ast.GeometryOption):
                if arg.kind == "REFERENCE":
                    uses.extend((field, owner, False) for field in arg.arguments)
                break
            if kind == XACT:
                uses.append((arg, owner, True))
                break
            name = arg.name if isinstance(arg, ast.TraceName) else arg.value
            if name:
                target = foundry if kind == FOUNDRY else custom
                target.setdefault(name, []).append((owner, arg))
    if not declared:
        return
    for name, sites in custom.items():
        for owner, site in sites:
            if any(compatible(r, owner) for r, _ in foundry.get(name, ())):
                v.error("semantic.pex.corner_conflict", "Custom name is already a foundry corner", site)
    for field, owner, allow_custom in uses:
        name = field.name if isinstance(field, ast.TraceName) else field.value
        if not name or coverage(declared, owner) != 2:
            continue
        providers = {r for r, _ in foundry.get(name, ())}
        if allow_custom:
            providers.update(r for r, _ in custom.get(name, ()))
        level = coverage(providers, owner)
        if level < 2:
            (v.warning if level else v.error)("semantic.pex.unknown_corner", "Process corner is not defined on all paths", field)
