"""Unused-device options for PEX netlist output."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .lvs_select_devices import selector_name
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .semantic_device_types import _component
from .tokens import TokenType as T


HEADS = {("PEX", "NETLIST", "FILTER", "UNUSED", word) for word in ("OPTION", "OPTIONS")}
_FAMILIES = {"AG": "M", "RC": "R", "RE": "C", "RG": "D"}
_SIDES = ("SOURCE", "LAYOUT")
_KEYS = set(_FAMILIES).union(_SIDES, {"DEVICES"})
_INVALID = "semantic.directive.invalid_value"


def _field(p, i):
    """Return the option, an empty string for an operand, or None at a statement boundary."""
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
            or p._field_definition(i) or next_field_infix(p, i)):
        return None
    if t.raw == "(":
        end = atom_end(p, i)
        if end is not None and head(p, end, p._segmenter.config.infix_words):
            return None
    if t.type == T.IDENT and atom_end(p, i) == i + 1:
        if t.value in _KEYS:
            # SOURCE PATH and LAYOUT PRIMARY are independent commands.
            if t.value in _SIDES and match_tokens(p.tokens, i):
                return None
            return t.value
        if p._field_starts_statement(i):
            return None
    return ""


def _issue(p, i, message):
    end = i
    while _field(p, end) is not None:
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _selector_start(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type not in NAME_PART_TYPES:
        return i
    end = atom_end(p, i)
    if end is None:
        _issue(p, i, "Expected a qualified name")
    # A dangling qualifier must not turn the next row into part of a selector
    # or make a following assignment appear to start at this name.
    for sep in range(i + 1, end):
        if p.tokens[sep].raw in {":", "::"} and p.tokens[sep+1].type == T.NEWLINE:
            j = p._next_non_newline_index(sep + 1)
            if _field(p, j) is None and p.tokens[p._next_non_newline_index(end)].raw != ")":
                _issue(p, sep, "Expected a qualified name")
    return i


def _devices(p, start):
    p.pos = start + 1
    selectors = []
    while _field(p, i := _selector_start(p)) == "":
        component = selector_name(p)
        if component is None:
            _issue(p, i, "Expected a device component type")
        model = None
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "(" and _field(p, j) is not None:
            p.pos = j + 1
            k = _selector_start(p)
            model = selector_name(p, model=True)
            if model is None:
                _issue(p, k, "Expected a component subtype")
            if not p._take_field_token(T.SYMBOL, ")"):
                _issue(p, p._next_non_newline_index(), "Expected ')' after a component subtype")
        selectors.append(p._finish_node(ast.DeviceSelector(component, model), i))
    if not selectors:
        _issue(p, i, "Expected a device after DEVICES")
    return p._finish_node(ast.GeometryOption("DEVICES", selectors), start)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    key = _field(p, i)
    while key in _FAMILIES:
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(key, []), i))
        i = p._next_non_newline_index()
        key = _field(p, i)
    if not args and key is not None:
        _issue(p, i, "Expected a PEX unused-device filter option")
    for side in _SIDES:
        if key == side:
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(key, []), i))
            i = p._next_non_newline_index()
            key = _field(p, i)
    if key == "DEVICES":
        args.append(_devices(p, i))
        i = p._next_non_newline_index()
        key = _field(p, i)
    if key is not None:
        _issue(p, i, "Unexpected field in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a PEX unused-device filter option", node)
        return
    if not all(isinstance(opt, ast.GeometryOption) for opt in node.arguments):
        v.error("semantic.directive.argument_shape", "Expected unused-device filter options", node)
        return
    devices = node.arguments[-1]
    if devices.kind != "DEVICES":
        return
    families = {_FAMILIES[opt.kind] for opt in node.arguments if opt.kind in _FAMILIES}
    for selector in devices.arguments:
        component = selector.component_type
        for name in (component, selector.component_subtype):
            if isinstance(name, ast.StringLiteral) and not name.value:
                v.error(_INVALID, "Expected a nonempty device name", name)
        # User-defined components need not have a locally known family.
        family, _ = _component(component, types=False)
        if family and family not in families:
            v.error(_INVALID, "Device is incompatible with the selected filter options", component)
