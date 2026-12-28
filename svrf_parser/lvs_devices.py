"""LVS device classification, mapping and comparison filters."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import head, next_field_infix, no_extra_field
from .tokens import TokenType as T

TYPE = ("LVS", "DEVICE", "TYPE")
MAP = ("LVS", "MAP", "DEVICE")
FILTER = ("LVS", "FILTER")
UNUSED = ("LVS", "FILTER", "UNUSED", "OPTION")
HEADS = {TYPE, MAP, FILTER, UNUSED}

_SIDES = {"LAYOUT", "SOURCE"}
_ACTIONS = {"OPEN", "SHORT"}
_FILTER_KEYS = _ACTIONS | _SIDES | {"COMPONENTS", "PROPERTY"}
_UNUSED_KEYS = _SIDES | {"DEVICES", "PROPERTY"}
_FLAGS = frozenset(
    "AB AC AD AE AF AG AH AI AJ AK B C D E EG F FF FG FY G GF GG GY H I IH INV J K KF "
    "L M MG N NP O P Q RB RC RD RE RF RG S T U V YB YC ZB ZC ZD ZE".split()
)
_RELATIONS = {"<", "<=", "==", "!=", ">=", ">"}
_PIN_HINTS = {"B", "C", "D", "E", "G", "N", "P", "S", "POS", "NEG"}


def _word(p, i, keys):
    if not head(p, i, keys):
        return None
    word = p.tokens[i].value
    # LAYOUT PATH, SOURCE PRIMARY etc. start new statements, not side qualifiers.
    if word in _SIDES and match_tokens(p.tokens, i):
        return None
    return word


def _available(p, i, reserved, *, required=False):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i):
        return False
    if t.type == T.STRING:
        return True
    if t.value in reserved:
        return False
    if required:
        if i == p.pos:
            return True
        # A wrapped keyword-shaped name is unambiguous before its closing
        # delimiter or the next option. Do not extend an optional name list.
        after = p._next_non_newline_index(i + 1)
        if p.tokens[after].raw in {")", "["} or _word(p, after, reserved):
            return True
    return not p._field_starts_statement(i) and not next_field_infix(p, i, reserved)


def _name(p, label, reserved=(), *, pin=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    valid = (t.type in {T.IDENT, T.STRING} and t.value) if pin else _available(p, i, reserved, required=True)
    if not valid:
        p._field_error("Expected " + label, i)
    p.pos = i + 1
    name = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(t.raw)
    return p._finish_node(name, i)


def _parameter(p, label):
    if not p._take_field_token(T.SYMBOL, "("):
        return None
    name = _name(p, label)
    if not p._take_field_token(T.SYMBOL, ")"):
        p._field_error("Expected ')' after " + label, p._next_non_newline_index())
    return name


def _selector(p, reserved):
    i = p._next_non_newline_index()
    name = _name(p, "a device component type", reserved)
    return p._finish_node(ast.DeviceSelector(name, _parameter(p, "a component subtype")), i)


def _option(p, i, word, fields=None):
    return p._finish_node(ast.GeometryOption(word, fields or []), i)


def _sides(p, args):
    start = len(args)
    for word in ("LAYOUT", "SOURCE"):
        i = p._next_non_newline_index()
        if _word(p, i, _SIDES) == word:
            p.pos = i + 1
            args.append(_option(p, i, word))
    return len(args) != start


def _pin_fence(t):
    return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}


def _unfinished_pins(p, opening):
    row = opening
    while row and p.tokens[row - 1].type != T.NEWLINE:
        row -= 1
    end = opening + 1
    while True:
        i = p._next_non_newline_index(end)
        t = p.tokens[i]
        if _pin_fence(t):
            return end
        if _word(p, i, _SIDES):
            end = i + 1
            continue
        eq = p._next_non_newline_index(i + 1)
        if t.type not in {T.IDENT, T.STRING} or p.tokens[eq].raw not in {"=", "=="}:
            if i != end or p._field_starts_statement(i):
                return end
            end = i + 1
            continue

        # An isolated name=value at statement indentation might be a layer
        # alias. Pin spellings are recovery hints, not grammar restrictions.
        rhs = p._next_non_newline_index(eq + 1)
        value = p.tokens[rhs]
        more = (value.type != T.EOF and p.tokens[rhs + 1].type in {T.IDENT, T.STRING}
                and p.tokens[rhs + 2].raw == "=")
        if not more and i != end and t.col <= p.tokens[row].col and t.value.upper() not in _PIN_HINTS:
            return end
        if not more and (p._segmenter.starts_operation_at(rhs) or p._segmenter.starts_infix_line(rhs)):
            return end
        if (value.type not in {T.IDENT, T.STRING, T.NUMBER} or p._field_definition(rhs)
                or rhs != eq + 1 and p._field_starts_statement(rhs)):
            end = eq + 1
        else:
            end = rhs + 1


def _pin_recovery_end(p, opening):
    # A bad list can be followed by more lists or bare side qualifiers.
    # Never claim a command such as LAYOUT PATH or cross a scope boundary.
    end = opening
    while True:
        i = p._next_non_newline_index(end)
        if _word(p, i, _SIDES):
            end = i + 1
        elif p.tokens[i].raw == "[":
            close = p._segmenter.closing_bracket(i)
            if close is None:
                return _unfinished_pins(p, i)
            for j in range(i + 1, close):
                if _pin_fence(p.tokens[j]):
                    return j
            end = close + 1
        else:
            return end


def _recover_pins(p, error, i):
    # A malformed header can fail before reaching the opening bracket.
    while p.tokens[i].type in {T.IDENT, T.STRING, T.NUMBER} or p.tokens[i].raw in {"(", ")"}:
        if p._field_starts_statement(i) and not _word(p, i, _SIDES):
            return
        i = p._next_non_newline_index(i + 1)
    if p.tokens[i].raw == "[":
        error.recovery_end = _pin_recovery_end(p, i)
        error.recovery_limit = p._next_non_newline_index(error.recovery_end)


def _pin_map(p, opening):
    close = p._segmenter.closing_bracket(opening)
    if close is None:
        p._field_error("Unclosed LVS DEVICE TYPE pin mapping", opening)
    p.pos = opening + 1
    pins = []
    try:
        while (i := p._next_non_newline_index()) < close:
            builtin = _name(p, "a built-in pin name", pin=True)
            if not p._take_field_token(T.SYMBOL, "="):
                p._field_error("Expected '=' in pin mapping", p._next_non_newline_index())
            user = _name(p, "a user pin name", pin=True)
            pins.append(p._finish_node(ast.DevicePinMapping(builtin, user), i))
        if len(pins) < 2:
            p._field_error("Expected at least two pin mappings", close)
    except ParseError as error:
        _recover_pins(p, error, opening)
        raise
    p.pos = close + 1
    return p._finish_node(ast.BracketExpr(pins), opening)


def _device_type(p, args):
    i = p._next_non_newline_index()
    if p.tokens[i].type != T.IDENT:
        p._field_error("Expected a built-in device type", i)
    args.append(_name(p, "a built-in device type", _SIDES))
    args.append(_name(p, "a user device type", _SIDES))
    while _available(p, i := p._next_non_newline_index(), _SIDES):
        args.append(_name(p, "a user device type", _SIDES))
    if p.tokens[i].raw == "[":
        args.append(_pin_map(p, i))


def _bound(p, i, *, numeric):
    op = p.tokens[i].raw
    p.pos = i + 1
    j = p._next_non_newline_index()
    t = p.tokens[j]
    k = p._next_non_newline_index(j + 1) if t.raw in {"+", "-"} else j
    if p.tokens[k].type == T.NUMBER:
        x = p.tokens[k].value
        val = ast.NumberLiteral(-x if t.raw == "-" else x)
    elif not numeric and _available(p, j, _FILTER_KEYS, required=True):
        val = ast.StringLiteral(t.value) if t.type == T.STRING else ast.LayerRef(t.value)
    else:
        p._field_error("Expected a filter comparison value", j)
    p.pos = k + 1
    return p._finish_node(ast.Constraint(op, p._finish_node(val, j)), i)


def _property(p, *, unused=False):
    start = p._next_non_newline_index()
    name = _name(p, "a filter property", _UNUSED_KEYS if unused else _FILTER_KEYS)
    param = None if unused else _parameter(p, "a SPICE parameter")
    bounds = []
    while p.tokens[i := p._next_non_newline_index()].raw in _RELATIONS:
        if len(bounds) >= (1 if unused else 2):
            p._field_error("Unexpected extra filter constraint", i)
        bounds.append(_bound(p, i, numeric=unused))
    if unused and not bounds:
        p._field_error("Expected a property comparison", i)
    return p._finish_node(ast.FilterProperty(name, param, bounds), start)


def _selectors(p, i, kind, reserved):
    p.pos = i + 1
    selectors = [_selector(p, reserved)]
    while _available(p, p._next_non_newline_index(), reserved):
        selectors.append(_selector(p, reserved))
    return _option(p, i, kind, selectors)


def _filter(p, args):
    i = p._next_non_newline_index()
    if head(p, i, {"COMPONENTS"}):
        args.append(_selectors(p, i, "COMPONENTS", _FILTER_KEYS))
        i = p._next_non_newline_index()
        if head(p, i, {"PROPERTY"}):
            p.pos = i + 1
            args.append(_option(p, i, "PROPERTY", [_property(p)]))
    else:
        args.append(_selector(p, _FILTER_KEYS))
        if _available(p, p._next_non_newline_index(), _FILTER_KEYS):
            args.append(_property(p))

    # The examples also put SOURCE before OPEN.
    before = _sides(p, args)
    i = p._next_non_newline_index()
    if head(p, i, {"OPEN"}):
        p.pos = i + 1
        args.append(_option(p, i, "OPEN"))
    elif head(p, i, {"SHORT"}):
        while head(p, i := p._next_non_newline_index(), {"SHORT"}):
            p.pos = i + 1
            pins = []
            while _available(p, p._next_non_newline_index(), _FILTER_KEYS):
                pins.append(_name(p, "a pin", _FILTER_KEYS))
            args.append(_option(p, i, "SHORT", pins))
    else:
        p._field_error("Expected OPEN or SHORT in LVS FILTER", i)
    if not before:
        _sides(p, args)


def _unused(p, args):
    while head(p, i := p._next_non_newline_index(), _FLAGS):
        p.pos = i + 1
        args.append(_option(p, i, p.tokens[i].value))
    if not args:
        p._field_error("Expected a filter option", i)
    if head(p, i, {"PROPERTY"}):
        if len(args) != 1 or args[0].kind not in {"AB", "AG"}:
            p._field_error("PROPERTY requires a single AB or AG option", i)
        p.pos = i + 1
        props = [_property(p, unused=True)]
        while _available(p, p._next_non_newline_index(), _UNUSED_KEYS):
            props.append(_property(p, unused=True))
        args.append(_option(p, i, "PROPERTY", props))
    _sides(p, args)
    i = p._next_non_newline_index()
    if head(p, i, {"DEVICES"}):
        args.append(_selectors(p, i, "DEVICES", _UNUSED_KEYS))


def _parse(p, words, end):
    start = p._cur()
    p.pos = end
    command = tuple(words)
    args = []
    if command == FILTER:
        _filter(p, args)
        reserved = _FILTER_KEYS
    elif command == UNUSED:
        _unused(p, args)
        reserved = _UNUSED_KEYS
    else:
        if command == MAP:
            args.extend((_selector(p, _SIDES), _selector(p, _SIDES)))
        else:
            _device_type(p, args)
        _sides(p, args)
        reserved = _SIDES
    i = p._next_non_newline_index()
    if _word(p, i, reserved) or p.tokens[i].raw == "[" or p.tokens[i].raw in _RELATIONS:
        p._field_error("Unexpected option in " + " ".join(words), i)
    no_extra_field(p, " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def parse(p, words, end):
    try:
        return _parse(p, words, end)
    except ParseError as error:
        # Interior errors already have the enclosing list's recovery range.
        if error.recovery_end == p.pos:
            i = p._next_non_newline_index()
            if tuple(words) == TYPE or p.tokens[i].raw == "[":
                _recover_pins(p, error, i)
        raise
