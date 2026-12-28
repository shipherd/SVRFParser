"""Property ratio checks for split gates."""

from . import ast, lvs_devices, lvs_gate_tolerance, lvs_netlist_property
from .command_dictionary import DRC_LAYOUT_FORMATS, layout_system_contract
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, next_field_infix, scalar_end
from .name_syntax import SpelledName, ascii_name_key as fold
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding, intersection
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("LVS", "SPLIT", "GATE", "RATIO")}
_SIDES = ("LAYOUT", "SOURCE")
_PARAMETERS = {"W", "L", "C", "R", "A", "P"}
_INVALID = "semantic.directive.invalid_value"
_PREFIX = "semantic.lvs_split_ratio."


def _side(p, i):
    word = lvs_devices._word(p, i, _SIDES)
    return word if word and atom_end(p, i) == i + 1 else None


def _boundary(p, i):
    if _side(p, i):
        return next_field_infix(p, i, _SIDES) or lvs_netlist_property._postfix_measure(p, i + 1)
    return lvs_netlist_property._boundary(p, i)


def _field_boundary(p, i):
    if not _boundary(p, i):
        return False
    # A prefix boolean with two inputs does not own the preceding field.
    if p.tokens[i].raw == "(" or next_field_infix(p, i, _SIDES):
        op = atom_end(p, i)
        if op is not None and p._field_starts_statement(op):
            right = atom_end(p, p._next_non_newline_index(op + 1))
            if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                    and not p._field_definition(right) and not p._field_starts_statement(right)):
                return False
    return True


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or _side(p, i) or _field_boundary(p, i)


def _parameter(p):
    # A separated, grouped variable can supply the tolerance itself.
    opening = p._next_non_newline_index()
    if p.tokens[opening].raw == "(" and p.tokens[opening].offset > p.tokens[p.pos-1].end_offset:
        i = p._next_non_newline_index(opening + 1)
        if p.tokens[i].type == T.IDENT and p.tokens[i].value not in _PARAMETERS:
            end = atom_end(p, i)
            if end and p.tokens[close := p._next_non_newline_index(end)].raw == ")":
                after = p._next_non_newline_index(close + 1)
                if _side(p, after) or _boundary(p, after):
                    return None
    return lvs_gate_tolerance._parameter(p, subtype=False)


def _tolerance(p, i):
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric split gate tolerance")
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, "Expected a numeric split gate tolerance")
    try:
        value = argument(p, _SIDES, "Split gate ratio", "a numeric tolerance", numeric=True)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    for label in ("a component type", "a property name"):
        i = p._next_non_newline_index()
        if _boundary(p, i):
            return ast.Directive(words, args, **p._loc(start))
        if _side(p, i) or p.tokens[i].type not in {T.IDENT, T.STRING}:
            _issue(p, i, "Expected " + label)
        name = lvs_netlist_property._name(p, i, label)
        if not args:
            field = ast.DeviceSelector(name, None)
        else:
            field = ast.FilterProperty(name, _parameter(p), [])
        args.append(p._finish_node(field, i))

    while True:
        i = p._next_non_newline_index()
        side = _side(p, i)
        boundary = _field_boundary if side or len(args) == 2 else _boundary
        if boundary(p, i):
            break
        if side:
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(side, []), i))
        elif len(args) == 2 or p.tokens[i].type == T.NUMBER:
            args.append(_tolerance(p, i))
        else:
            _issue(p, i, "Unexpected field after split gate tolerance")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    if len(node.arguments) >= 3 and not isinstance(node.arguments[2], ast.GeometryOption):
        yield "scalar", node.arguments[2]


def _text(name):
    return name.value if isinstance(name, ast.StringLiteral) else name.name


def _problem(args):
    if len(args) < 3 or isinstance(args[2], ast.GeometryOption):
        return "semantic.directive.argument_shape", "Expected a component, property and split gate tolerance", None
    device, prop = args[:2]
    for name in (device.component_type, prop.property_name):
        if not _text(name):
            return _INVALID, "Expected a nonempty name", name
    if prop.parameter and fold(_text(prop.parameter)) not in _PARAMETERS:
        return _INVALID, "Invalid SPICE parameter for a split gate ratio", prop.parameter
    last = -1
    for option in args[3:]:
        if not isinstance(option, ast.GeometryOption) or _SIDES.index(option.kind) <= last:
            return _INVALID, "Unexpected or repeated split gate ratio field", option
        last = _SIDES.index(option.kind)
    return None


def validate(v, node, scope):
    if problem := _problem(node.arguments):
        code, message, site = problem
        v.error(code, message, site or node)
        return
    value = node.arguments[2]
    v._validate_value(value, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    x = constant_number(value, lookup=lookup, on_error=v.error)
    if (x is None and isinstance(value, ast.NumberLiteral)) or (x is not None and x < 0):
        v.error(_INVALID, "Split gate tolerance must be nonnegative", value)


_DEFAULTS = {**dict.fromkeys(("MN", "MP", "MD", "ME"), ("W", "L")),
             "D": ("A", "P"), "R": ("R",), "C": ("C",)}
_NONNUMERIC = {"VECTOR", "VSTRING", "VNETID", "EMPTYSTRING", "SPROPERTY", "PSPROPERTY",
               *(f"DFM_{kind}_{suffix}" for kind in ("VEC", "VECTOR", "STR", "STRING") for suffix in ("VAL", "VALUE"))}


def _bad_property(device, key):
    # Only reject known output types. Macros and direct property transfers are opaque.
    annotation = device.annotation_program
    if (device.cmacro or device.text_property_layers
            or device.annotation_layers and not (annotation and (annotation.properties or annotation.body))):
        return False
    found = False
    if not isinstance(device.property_specification, ast.PropertyBlock):
        element = device.device_type or device.device_name
        found = key in _DEFAULTS.get(fold(element), ())
    for program in device.programs:
        declared = any(fold(name) == key for name in program.properties)
        computed = False
        for item in program.body:
            if isinstance(item, ast.PropertyDeclaration):
                declared |= any(fold(name) == key for name in item.properties)
            elif not isinstance(item, ast.LayerAssignment):
                # Conditional or generated computations may provide this output.
                computed = True
            elif fold(item.name) == key:
                computed = True
                value = item.expression
                if (isinstance(value, ast.StringLiteral)
                        or isinstance(value, ast.FuncCall) and value.name in _NONNUMERIC):
                    return True
        found |= declared and computed
    return not found


def _overlap(left, right):
    return {r for a in left for b in right if (r := intersection(a, b)) is not None}


def _element(node):
    # DEVICE stores a normalized identifier, but TYPES compares its spelling.
    name = node.device_type or node.device_name
    if name and (text := node.source_text):
        parts = text.split(None, 2)
        if len(parts) > 1:
            spelling = parts[1][:len(name)]
            if fold(spelling) == name:
                return spelling
    return name


def _extraction(report, device, prop, name, key, region, declarations, cases, geometric, excluded):
    level = coverage_excluding(geometric, excluded, region)
    if not level:
        return
    if prop.parameter:
        report(level, "mask_spice", "Extracted devices cannot use a SPICE parameter", prop.parameter)
        return
    exact, folded, bad, other_bad = set(), set(), set(), set()
    for node, row, certain in declarations:
        same = not cases or _element(node) == name
        (exact if same else folded).add(row)
        if certain and _bad_property(node, key):
            (bad if same else other_bad).add(row)
    missing = coverage_excluding(geometric, excluded | exact | folded, region)
    if folded:
        missing = max(missing, coverage_excluding(_overlap(geometric, cases), excluded | exact, region))
    if missing:
        report(missing, "device", "No matching DEVICE for the split gate ratio", device)
    invalid = max(coverage_excluding(_overlap(geometric, bad), excluded, region),
                  coverage_excluding(_overlap(geometric, other_bad), excluded | cases, region))
    if invalid:
        report(invalid, "property", "Expected a numeric scalar property on every matching DEVICE", prop)


def finish(v, statements):
    cases, devices, rules = set(), {}, []
    geometric, excluded = ({s: set() for s in _SIDES} for _ in range(2))
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.Device):
            element = node.device_type or node.device_name
            if element:
                devices.setdefault(fold(element), []).append((node, region, certain))
        elif isinstance(node, ast.Directive):
            words = tuple(node.keywords)
            if words[:2] in {("LAYOUT", "SYSTEM"), ("SOURCE", "SYSTEM")}:
                values = node.keywords[2:] + node.arguments
                mask = certain and layout_system_contract(values) is None and values[0] in DRC_LAYOUT_FORMATS
                (geometric if mask else excluded)[words[0]].add(region)
            elif certain and words[:3] == ("LVS", "COMPARE", "CASE") and "STRICT" not in words:
                if any(x in ("YES", "TYPES") for x in node.keywords[3:] + node.arguments):
                    cases.add(region)
            elif certain and words in HEADS and not _problem(node.arguments):
                rules.append((node.arguments, region))

    def report(level, code, message, site):
        (v.error if level == 2 else v.warning)(_PREFIX + code, message, site)

    previous = {}
    for args, region in rules:
        device, prop = args[:2]
        name, key = _text(device.component_type), fold(_text(prop.property_name))
        sides = tuple(a.kind for a in args[3:]) or _SIDES
        # Track both combined and single-side queries, independent of the SPICE letter.
        owners = previous.setdefault((fold(name), key), {})
        folded = owners.setdefault((None, sides), set())
        level = coverage_excluding(folded, cases, region)
        if cases:
            level = max(level, coverage(owners.get((name, sides), ()), region))
        if level:
            report(level, "duplicate", "Repeated split gate ratio for this property", prop)
        for query in (_SIDES, *((side,) for side in sides)):
            owners.setdefault((None, query), set()).add(region)
            if cases:
                owners.setdefault((name, query), set()).add(region)
        for side in sides:
            if geometric[side]:
                _extraction(report, device, prop, name, key, region, devices.get(fold(name), ()),
                            cases, geometric[side], excluded[side])
