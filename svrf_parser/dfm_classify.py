"""DFM CLASSIFY property groups and per-property tolerances."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

_MODES = {"ALL", "UNIQUE"}
_TOLERANCES = {"ABSOLUTE", "RELATIVE"}
_FIELDS = _MODES | _TOLERANCES | {"NOHIER", "KEEPPROPS", "FLOATVAL", "DUPCOUNT", "PROPERTY"}
_CMP = PARSER_SPEC.table("comparison_symbols")


def _option(p, start, args):
    return p._finish_node(ast.GeometryOption(p.tokens[start].value, args), start)


def _reserved(p, i):
    return fields.head(p, i, _FIELDS)


def _argument(p, owner, *, layer=False):
    what = "an input layer" if layer else "a numeric tolerance"
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, owner, what)
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        fields.reject_bracket_field(p, owner)
    # Bound malformed expressions before they can consume the next definition.
    if not p._field_definition(i) and (
            _reserved(p, i) or layer and t.raw == "(" and fields.atom_end(p, i) is None
            or not layer and (t.type == T.STRING or fields.scalar_end(p, i, _reserved) is None)):
        p.pos = i
        p._field_error(f"{owner} requires {what}", i)
    return fields.argument(p, _FIELDS, owner, what, layer=layer, numeric=not layer)


def _properties(p):
    args = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if fields.keep_infix_line(p, i, "PROPERTY", None if args else "a property name"):
            break
        if t.type not in {T.IDENT, T.STRING} or _reserved(p, i) or p._field_definition(i):
            break
        # A bare name such as AREA may also start the next operation.
        if t.type == T.IDENT and (t.value in p._segmenter.config.infix_words or
                (args or i != p.pos) and p._field_starts_statement(i)
                and not fields.head(p, p._next_non_newline_index(i+1), _TOLERANCES)):
            break
        if not t.value:
            p.pos = i
            p._field_error("Expected a nonempty property name", i)
        p.pos = i
        args.append(p._finish_node(ast.DfmPropertyLabel(p._parse_name(preserve_case=True)), i))
        j = p._next_non_newline_index()
        if fields.head(p, j, _TOLERANCES) and not fields.keep_infix_line(p, j, "PROPERTY"):
            p.pos = j+1
            args.append(_option(p, j, [_argument(p, p.tokens[j].value)]))
    if not args:
        if t.raw == "[":
            p.pos = i
            fields.reject_bracket_field(p, "PROPERTY")
        if _reserved(p, i) or t.type == T.NUMBER and not p._field_definition(i):
            p.pos = i
        p._field_error("PROPERTY requires a property name", i)
    return args


def _parse(p, loc, op_name):
    fields.resume_before_field(p, 1, _FIELDS)
    layer = _argument(p, op_name, layer=True)
    modifiers, seen = [], set()
    # Output flags may precede or follow the property list.
    while True:
        i = p._next_non_newline_index()
        if not _reserved(p, i) or fields.keep_infix_line(p, i, op_name):
            break
        key = p.tokens[i].value
        p.pos = i+1
        if (key in seen or key in _MODES and seen & _MODES or key in _TOLERANCES or key == "KEEPPROPS"):
            p._field_error("Unexpected or repeated " + key + " in " + op_name, i)
        seen.add(key)
        args = []
        if key == "PROPERTY":
            args = _properties(p)
        elif key == "UNIQUE":
            j = p._next_non_newline_index()
            if fields.head(p, j, {"KEEPPROPS"}) and not fields.keep_infix_line(p, j, op_name):
                p.pos = j+1
                args.append(_option(p, j, []))
        modifiers.append(_option(p, i, args))
    if "PROPERTY" not in seen:
        p._field_error(op_name + " requires PROPERTY", i)
    if p.tokens[i].raw in _CMP:
        p.pos = i
        p._field_error("Unexpected constraint after " + op_name, i)
    if p.tokens[p.pos].raw == "[":
        fields.reject_bracket_field(p, op_name)
    fields.no_extra_field(p, op_name)
    return ast.DRCOp(op_name, [layer], [], modifiers, **loc)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        return _parse(p, loc, op_name)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
