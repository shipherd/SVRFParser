"""Device property tolerances for LVS gate recognition."""

from . import ast, lvs_devices, lvs_netlist_property
from .exceptions import ParseError
from .lvs_consistency import ComparisonRules
from .measurement_fields import argument, atom_end, next_field_infix, scalar_end
from .name_syntax import SpelledName, ascii_name_key as fold
from .preprocessor_guards import configuration_rows, coverage_excluding
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("LVS", "RECOGNIZE", "GATES", "TOLERANCE")}
_MODES = {"SERIES", "PARALLEL"}
_SIDES = {"LAYOUT", "SOURCE"}
_KEYS = _MODES | _SIDES | {"STRING"}
_ORDER = ("STRING", "SERIES", "PARALLEL", "LAYOUT", "SOURCE")
_INVALID = "semantic.directive.invalid_value"
_SHAPE = "semantic.directive.argument_shape"


def _key(p, i):
    word = lvs_devices._word(p, i, _KEYS)
    return word if word and atom_end(p, i) == i + 1 else None


def _boundary(p, i):
    # Reuse the property-name rules except for this command's option words.
    if _key(p, i):
        return next_field_infix(p, i, _KEYS) or lvs_netlist_property._postfix_measure(p, i + 1)
    return lvs_netlist_property._boundary(p, i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a gate tolerance name")
    end = lvs_netlist_property._name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Expected a qualified name")
    if p._field_definition(i):
        _issue(p, i, "Expected a gate tolerance name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    raw = "".join(part.raw for part in p.tokens[i:end] if part.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def _parameter(p, *, subtype):
    opening = p._next_non_newline_index()
    if p.tokens[opening].raw != "(" or _boundary(p, opening):
        return None
    i = p._next_non_newline_index(opening + 1)
    # A single name qualifies the property; grouped arithmetic is a tolerance.
    if p.tokens[i].raw == ")":
        _issue(p, i, "Expected a gate tolerance name")
    end = atom_end(p, i)
    after = p.tokens[p._next_non_newline_index(end)].raw if end else None
    if after != ")" and _boundary(p, i):
        _issue(p, i, "Expected a gate tolerance name")
    if not subtype and (p.tokens[i].type not in {T.IDENT, T.STRING}
                        or after in {"+", "-", "*", "/", "%", "^", "("}):
        return None
    name = _name(p, i)
    if not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after gate tolerance name")
    return name


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or _key(p, i) or _boundary(p, i)


def _scalar(p, i):
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric gate tolerance")
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, "Expected a numeric gate tolerance")
    value = argument(p, _KEYS, "Gate tolerance", "a numeric value", numeric=True)
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end):
    start = p._cur()
    if p._field_definition(end - 1):
        p.pos = end - 1
        _issue(p, p.pos, "Expected TOLERANCE before a device selector")
    p.pos = end
    args = []
    for subtype in (True, False):
        i = p._next_non_newline_index()
        if _boundary(p, i):
            return ast.Directive(words, args, **p._loc(start))
        if _key(p, i):
            _issue(p, i, "Expected a component type and property before tolerance options")
        name = _name(p, i)
        param = _parameter(p, subtype=subtype)
        field = ast.DeviceSelector(name, param) if subtype else ast.FilterProperty(name, param, [])
        args.append(p._finish_node(field, i))

    string = False
    while not _boundary(p, i := p._next_non_newline_index()):
        key = _key(p, i)
        if not key:
            if len(args) != 2 and p.tokens[i].type != T.NUMBER:
                _issue(p, i, "Unexpected field after gate tolerance")
            args.append(_scalar(p, i))
            continue
        p.pos = i + 1
        values = []
        if key == "STRING":
            string = True
        elif key in _MODES and not string:
            j = p._next_non_newline_index()
            if not _key(p, j) and not _boundary(p, j):
                values.append(_scalar(p, j))
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
    return ast.Directive(words, args, **p._loc(start))


def _text(name):
    return name.value if isinstance(name, ast.StringLiteral) else name.name


def _kind(field):
    return field.kind if isinstance(field, ast.GeometryOption) else "NUMBER"


def fields(node):
    for field in node.arguments[2:]:
        if isinstance(field, ast.GeometryOption):
            for value in field.arguments:
                yield "scalar", value
        else:
            yield "scalar", field


def _problem(args):
    if len(args) < 3 or _kind(args[2]) in _SIDES:
        return _SHAPE, "Expected a device, property and gate tolerance", None
    device, prop = args[:2]
    for name in (device.component_type, device.component_subtype, prop.property_name):
        if name and not _text(name):
            return _INVALID, "Expected a nonempty name", name
    first = _kind(args[2])
    if prop.parameter and (first == "STRING" or fold(_text(prop.parameter)) not in {"W", "L", "R", "C", "A", "P"}):
        return _INVALID, "Invalid SPICE parameter for this tolerance", prop.parameter
    last = _ORDER.index("PARALLEL") if first == "NUMBER" else -1
    for field in args[3:] if first == "NUMBER" else args[2:]:
        key = _kind(field)
        if key == "NUMBER" or _ORDER.index(key) <= last:
            return _INVALID, "Unexpected or repeated gate tolerance field", field
        if key in _MODES and first != "STRING" and not field.arguments:
            return _INVALID, "Expected a numeric tolerance after " + key, field
        last = _ORDER.index(key)
    return None


def validate(v, node, scope):
    if problem := _problem(node.arguments):
        code, message, site = problem
        v.error(code, message, site or node)
        return
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for _, value in fields(node):
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        if x is not None and x < 0:
            v.error(_INVALID, "Gate tolerance must be nonnegative", value)


def finish(v, statements):
    guards = v.symbol_table.guards
    cases = (v.comparison_rules or ComparisonRules(statements, guards)).cases
    previous = {}
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        args = node.arguments
        if _problem(args):
            continue
        device, prop = args[:2]
        name = _text(device.component_type)
        model = _text(device.component_subtype) if device.component_subtype else ""
        sides = {_kind(a) for a in args[2:]} & _SIDES or _SIDES
        # An unqualified device is a fallback, not a conflict with a named subtype.
        key = fold(name), fold(model), fold(_text(prop.property_name))
        owners = previous.setdefault(key, {})
        conflicts = {}
        for (old, other, side), paths in owners.items():
            if side in sides:
                diff = name != old and bool(cases["TYPES"]), model != other and bool(cases["SUBTYPES"])
                conflicts.setdefault(diff, set()).update(paths)
        level = 0
        for (types, subtypes), paths in conflicts.items():
            excluded = cases["TYPES"] if types else set()
            if subtypes:
                excluded = excluded | cases["SUBTYPES"]
            level = max(level, coverage_excluding(paths, excluded, region))
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.lvs_gate_tolerance.duplicate", "Repeated gate tolerance for this property", prop)
        for side in sides:
            owners.setdefault((name, model, side), set()).add(region)
