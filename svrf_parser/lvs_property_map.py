"""LVS input property remapping and numeric property initialization."""

from . import ast, lvs_devices
from .exceptions import ParseError
from .measurement_fields import head, no_extra_field
from .name_syntax import ascii_name_key
from .tokens import TokenType as T

MAP = ("LVS", "PROPERTY", "MAP")
INITIALIZE = ("LVS", "PROPERTY", "INITIALIZE")
HEADS = {MAP, INITIALIZE}

_SIDES = {"SOURCE", "LAYOUT"}
_DECLARATION = {"PROP", "PROPERTY"}
_CONTROLS = _DECLARATION | {"DEBUG", "WARN"}
_SPICE = {"W", "L", "R", "C", "A", "P"}
# The replication examples abbreviate only the last two words.
_INPUT = {f"{a}_{b}_{c}" for a in ("INPUT", "INP")
          for b in ("NUMERIC", "NUM") for c in ("VALUE", "VAL")}
_FUNCTIONS = _INPUT | {"IS_MISSING", "ABS", "EXP", "LOG", "POW", "SQRT", "TRUNC"}


def _key(name):
    return ascii_name_key(name.value if isinstance(name, ast.StringLiteral) else name.name)


def _mapping(p):
    component = lvs_devices._name(p, "a device component type", _SIDES)
    target = lvs_devices._name(p, "a target property", _SIDES)
    start = p._next_non_newline_index()
    name = lvs_devices._name(p, "a database property", _SIDES)
    param = lvs_devices._parameter(p, "a SPICE parameter")
    prop = p._finish_node(ast.FilterProperty(name, param, []), start)
    i = p._next_non_newline_index()
    side = lvs_devices._word(p, i, _SIDES)
    if not side:
        p._field_error("Expected LAYOUT or SOURCE in LVS PROPERTY MAP", i)
    p.pos = i + 1
    return [component, target, prop, p._finish_node(ast.GeometryOption(side, []), i)]


def _program(p, opening, close):
    p.pos = opening + 1
    start = p._next_non_newline_index()
    if not head(p, start, _DECLARATION):
        p._field_error("Expected PROPERTY first in LVS PROPERTY INITIALIZE", start)
    p.pos = start + 1
    names = []
    while True:
        i = p._next_non_newline_index()
        if head(p, i, _CONTROLS) or p._field_definition(i):
            p._field_error("Expected a numeric property name", i)
        names.append(lvs_devices._name(p, "a numeric property name", pin=True))
        if not p._take_field_token(T.SYMBOL, ","):
            break
    controls = [p._finish_node(ast.GeometryOption("PROPERTY", names), start)]
    i = p._next_non_newline_index()
    if head(p, i, {"DEBUG"}):
        p.pos = i
        controls.append(p._device_debug(True))
        i = p._next_non_newline_index()
    if head(p, i, {"WARN"}):
        p.pos = i + 1
        controls.append(p._finish_node(ast.GeometryOption("WARN", []), i))
        i = p._next_non_newline_index()
    if head(p, i, _CONTROLS) or p.tokens[i].raw == "(":
        p._field_error("Unexpected control or parameter in LVS PROPERTY INITIALIZE", i)
    p.pos = i
    body = p._parse_property_block_body()
    if p.pos != close:
        p._field_error("Expected ']' after the initialization program", p.pos)
    p.pos = close + 1
    block = ast.PropertyBlock([_key(n) for n in names], body, controls)
    return p._finish_node(block, opening)


def _unfinished(p, opening):
    # In an unterminated block only claim assignments to declared outputs.
    # A new layer assignment, command or scope boundary still belongs outside.
    i = p._next_non_newline_index(opening + 1)
    if not head(p, i, _DECLARATION):
        return opening + 1
    outputs = set()
    while True:
        i = p._next_non_newline_index(i + 1)
        if p.tokens[i].type not in {T.IDENT, T.STRING} or p._field_definition(i):
            return i
        outputs.add(ascii_name_key(p.tokens[i].value))
        end = i + 1
        i = p._next_non_newline_index(end)
        if p.tokens[i].raw != ",":
            break
    while (t := p.tokens[i]).type not in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} and t.raw not in {"{", "}"}:
        if p._field_definition(i):
            if t.type not in {T.IDENT, T.STRING} or ascii_name_key(t.value) not in outputs:
                break
            if p.tokens[p._next_non_newline_index(i + 1)].raw != "=":
                break
        elif i != end and p._field_starts_statement(i):
            break
        end = i + 1
        i = p._next_non_newline_index(end)
    return end


def _recover_program(p, error, i):
    # A malformed selector can fail before '['. Never resume on a program-local
    # assignment, or look through a following independent statement for a '['.
    while p.tokens[i].type in {T.IDENT, T.STRING, T.NUMBER} or p.tokens[i].raw in {"(", ")"}:
        if p._field_starts_statement(i):
            return
        i = p._next_non_newline_index(i + 1)
    if p.tokens[i].raw != "[":
        return
    close = p._segmenter.closing_bracket(i)
    error.recovery_end = close + 1 if close is not None else _unfinished(p, i)
    error.recovery_limit = p._next_non_newline_index(error.recovery_end)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    block = None
    opening = None
    try:
        if tuple(words) == MAP:
            args = _mapping(p)
        else:
            selector = lvs_devices._selector(p, _SIDES)
            i = p._next_non_newline_index()
            if p.tokens[i].raw != "[":
                p._field_error("Expected an LVS PROPERTY INITIALIZE program", i)
            opening = i
            close = p._segmenter.closing_bracket(i)
            if close is None:
                p._field_error("Unclosed LVS PROPERTY INITIALIZE program", i)
            block = _program(p, i, close)
            # As in LVS REDUCE, the typed program lives in property_block.
            # The device block printer would put DEBUG/WARN before PROPERTY.
            args = [selector, p._verbatim_tokens(i, close + 1)]
            opening = None
        i = p._next_non_newline_index()
        if lvs_devices._word(p, i, _SIDES) or p.tokens[i].raw in {"[", "("}:
            p._field_error("Unexpected option in " + " ".join(words), i)
        no_extra_field(p, " ".join(words))
    except ParseError as error:
        _recover_program(p, error, opening if opening is not None else p._next_non_newline_index())
        raise
    return ast.Directive(words, args, block, **p._loc(start))


def _assigned(body, key):
    for stmt in body:
        if isinstance(stmt, ast.LayerAssignment) and ascii_name_key(stmt.name) == key:
            return True
        if isinstance(stmt, ast.IfExpr):
            if (_assigned(stmt.then_body, key) and _assigned(stmt.else_body, key)
                    and all(_assigned(arm, key) for _, arm in stmt.elseifs)):
                return True
        if isinstance(stmt, (ast.MacroCall, ast.Include, ast.IfDef)):
            return True  # Depends on expansion.
    return False


def _statements(v, body):
    # The shared property parser also accepts standalone expressions and
    # device-only declarations. They are not initialization statements.
    for stmt in body:
        if isinstance(stmt, ast.PropertyDeclaration):
            v.error("semantic.lvs_property.declaration", "Only one PROPERTY declaration is allowed", stmt)
        elif not isinstance(stmt, (ast.LayerAssignment, ast.IfExpr, ast.MacroCall, ast.Include, ast.IfDef)):
            v.error("semantic.lvs_property.statement", "Expected an assignment or conditional", stmt)


def _validate_program(v, block):
    outputs = {}
    for name in block.controls[0].arguments:
        key = _key(name)
        if key in outputs:
            v.error("semantic.lvs_property.duplicate_property", "Repeated initialized property", name)
        else:
            outputs[key] = name
    _statements(v, block.body)
    for stmt in block.body:
        for n in stmt.walk():
            if isinstance(n, ast.IfExpr):
                _statements(v, n.then_body)
                _statements(v, n.else_body)
                for _, arm in n.elseifs:
                    _statements(v, arm)
            if not isinstance(n, ast.FuncCall):
                continue
            fn = ascii_name_key(n.name)
            if fn not in _FUNCTIONS:
                v.error("semantic.lvs_property.function", "Unknown property initialization function", n)
            elif len(n.args) != (2 if fn == "POW" else 1):
                v.error("semantic.lvs_property.function_arity", "Incorrect number of function arguments", n)
            elif fn in _INPUT:
                arg = n.args[0]
                if not isinstance(arg, (ast.LayerRef, ast.StringLiteral)) or _key(arg) not in outputs:
                    v.error("semantic.lvs_property.input", "Expected a declared input property", arg)
    for key, site in outputs.items():
        if not _assigned(block.body, key):
            v.error("semantic.lvs_property.unassigned", "Property is not assigned on every branch", site)


def validate(v, node, scope):
    if not hasattr(v, "_lvs_properties"):
        v._lvs_properties = {}
    # Keep independent conditional arms and macro definitions separate.
    owner = scope.lexical_owners, scope.branch_path
    seen = v._lvs_properties.setdefault(owner, set())
    if tuple(node.keywords) == INITIALIZE:
        selector = node.arguments[0]
        model = selector.component_subtype
        key = INITIALIZE, _key(selector.component_type), _key(model) if model else None
        if key in seen:
            v.error("semantic.lvs_property.duplicate_initialize", "Repeated property initializer", selector)
        seen.add(key)
        _validate_program(v, node.property_block)
        return

    component, target, prop, side = node.arguments
    parameter = _key(prop.parameter) if prop.parameter else None
    if parameter is not None and parameter not in _SPICE:
        v.error("semantic.lvs_property.parameter", "Invalid SPICE parameter", prop.parameter)
    domain = _key(component), side.kind
    dst = domain, _key(target)
    src = domain, _key(prop.property_name), parameter
    if dst in seen:
        v.error("semantic.lvs_property.duplicate_target", "Repeated target property", target)
    elif src in seen:
        v.error("semantic.lvs_property.duplicate_input", "Repeated input property", prop)
    seen.update((dst, src))
