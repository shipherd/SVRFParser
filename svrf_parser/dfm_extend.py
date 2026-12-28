"""DFM extension outputs and enclosure expansion measurements."""

from . import ast, measurement_fields as fields
from .exceptions import ParseError
from .tokens import TokenType as T

EXTEND = "DFM EXTEND"
EXPAND = "DFM EXPAND ENCLOSURE"
OPS = {EXTEND, EXPAND}

_COLORS = {"COLOR_A", "COLOR_B"}
_MAXIMA = {"LINEENDMAX", "SIDEMAX"}
_REQUIRED = ("SIDE", "LINE", "END", "SPACE", "STEP")
_FLAGS = {"CONNECTED", "LIMITSIDES"}
_KEYS = _MAXIMA | set(_REQUIRED) | _FLAGS | {"NOTCH", "MAINTAIN", "SPACING", "PERPENDICULAR", "ALSO"}


def _extend(p):
    i = p._next_non_newline_index()
    fields.keep_infix_line(p, i, EXTEND, "a specification name")
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i)
            or fields.head(p, i, _COLORS)
            or i != p.pos and t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i)):
        p._field_error(EXTEND + " requires a specification name", i)
    if t.type == T.STRING:
        p.pos = i+1
        spec = ast.StringLiteral(t.value)
    else:
        p.pos = i
        spec = ast.TraceName(p._parse_name(preserve_case=True))
    spec = p._finish_node(spec, i)
    options = []
    while fields.head(p, i := p._next_non_newline_index(), _COLORS):
        if fields.keep_infix_line(p, i, EXTEND):
            break
        p.pos = i+1
        if options:
            p._field_error(EXTEND + " accepts only one output color", i)
        options.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    return [spec], options


def _layer(p, owner, label):
    return fields.argument(p, _KEYS, owner, label, layer=True, keep_next=True)


def _expand(p):
    fields.resume_before_field(p, 2, _KEYS)
    via = _layer(p, EXPAND, "a via layer")
    fields.resume_before_field(p, 1, _KEYS)
    metal = _layer(p, EXPAND, "a metal layer")
    options, seen = [], set()
    # The published forms place NOTCH on either side of SPACE. Only the
    # components of a compound field need to be adjacent.
    while True:
        i = p._next_non_newline_index()
        if not fields.head(p, i, _KEYS) or fields.keep_infix_line(p, i, EXPAND):
            break
        key = p.tokens[i].value
        p.pos = i+1
        if key in {"PERPENDICULAR", "ALSO"}:
            p._field_error("PERPENDICULAR ALSO requires a SPACING clause", i)
        if key != "SPACING" and key in seen:
            p._field_error("Repeated enclosure option " + key, i)
        if key in _MAXIMA and seen & _MAXIMA:
            p._field_error("LINEENDMAX and SIDEMAX are mutually exclusive", i)
        if key in {"NOTCH", "CONNECTED"} and seen & {"NOTCH", "CONNECTED"}:
            p._field_error("NOTCH and CONNECTED are mutually exclusive", i)
        seen.add(key)
        args = []
        if key == "MAINTAIN":
            fields.phrase(p, ("SPACING",), key)
            key = "MAINTAIN SPACING"
        elif key not in _FLAGS:
            args.append(fields.argument(p, _KEYS, key, "a distance", numeric=True, keep_next=True))
            if key == "SPACING":
                args.append(_layer(p, key, "a spacing layer"))
                j = p._next_non_newline_index()
                if fields.head(p, j, {"PERPENDICULAR"}) and not fields.keep_infix_line(p, j, EXPAND):
                    p.pos = j+1
                    fields.phrase(p, ("ALSO",), "PERPENDICULAR")
                    args.append(p._finish_node(ast.GeometryOption("PERPENDICULAR ALSO", []), j))
        options.append(p._finish_node(ast.GeometryOption(key, args), i))
    if not seen & _MAXIMA:
        p._field_error(EXPAND + " requires LINEENDMAX or SIDEMAX", i)
    for required in _REQUIRED:
        if required not in seen:
            p._field_error(EXPAND + " requires " + required, i)
    return [via, metal], options


def parse(p, loc, op_name):
    try:
        operands, options = _extend(p) if op_name == EXTEND else _expand(p)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, operands, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
