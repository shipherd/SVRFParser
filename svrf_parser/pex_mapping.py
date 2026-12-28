"""PEX backannotation mappings and CMP thickness data sources."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import head, keep_infix_line, no_extra_field, recover_field_row, reject_bracket_field
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

MAPFILE = ("PEX", "BA", "MAPFILE")
CMP = ("PEX", "CMP", "MODE")
HEADS = {MAPFILE, CMP}

_MAP_KEYS = {"CALIBREVIEW"}
_MODES = {"VCMP": "SUFFIX", "PRAESAGUS": "FILENAME", "CMPA": "SUFFIX"}
_CMP_KEYS = {*_MODES, *_MODES.values(), "DIRECTORY", "DEFAULT_DENSITY"}
_COMPARISONS = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC = PARSER_SPEC.table("arithmetic_bp")


def _key(p, i, keys):
    # A keyword followed by a compact pathname suffix is a name, not an option.
    if head(p, i, keys) and p._compact_field_end(i, path=True) == i + 1:
        return p.tokens[i].value
    return None


def _issue(p, message, i):
    # A malformed wrapped clause belongs to this command, but a following
    # declaration or operation must remain available to the next statement.
    t = p.tokens[i]
    if p._field_starts_statement(i) or p._segmenter.starts_infix_line(i):
        raise ParseError(message, t.line, t.col, t, recovery_end=p.pos, recovery_limit=i)
    p.pos = i
    try:
        p._field_error(message, i)
    except ParseError as error:
        recover_field_row(p, error)
        raise


def _name(p, keys, label):
    i = p._next_non_newline_index()
    keep_infix_line(p, i, label, "a name")
    keyword = p.tokens[i].type == T.IDENT and p._compact_field_end(i, path=True) == i + 1
    if keyword and (p.tokens[i].value in keys or p._field_starts_statement(i)):
        _issue(p, label + " requires a name", i)
    value = p._literal_field(path=True)
    if value is None:
        _issue(p, label + " requires a name", i)
    name = ast.StringLiteral(str(value)) if p.tokens[i].type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def _density(p):
    # GeometryOption formatters parenthesize negative numeric fields.
    start = p._next_non_newline_index()
    grouped = p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or p._field_definition(j):
        _issue(p, "DEFAULT_DENSITY requires a number", i)
    p.pos = j + 1
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, "Expected ')' after DEFAULT_DENSITY", p._next_non_newline_index())
    value = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), start)


def _cmp(p):
    start = p._next_non_newline_index()
    mode = _key(p, start, _MODES)
    if not mode:
        _issue(p, "Expected VCMP, PRAESAGUS or CMPA", start)
    p.pos = start + 1
    operand = _MODES[mode]
    i = p._next_non_newline_index()
    if _key(p, i, _CMP_KEYS) != operand:
        _issue(p, mode + " requires " + operand, i)
    p.pos = i + 1
    name = _name(p, _CMP_KEYS, operand)
    args = [p._finish_node(ast.GeometryOption(mode + " " + operand, [name]), start)]
    for key in ("DIRECTORY", "DEFAULT_DENSITY"):
        i = p._next_non_newline_index()
        if _key(p, i, _CMP_KEYS) == key:
            p.pos = i + 1
            value = _density(p) if key == "DEFAULT_DENSITY" else _name(p, _CMP_KEYS, key)
            args.append(p._finish_node(ast.GeometryOption(key, [value]), i))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    if tuple(words) == MAPFILE:
        keys = _MAP_KEYS
        args = [_name(p, keys, command)]
        i = p._next_non_newline_index()
        if _key(p, i, keys):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption("CALIBREVIEW", []), i))
    else:
        keys = _CMP_KEYS
        args = _cmp(p)
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        p.pos = i
        reject_bracket_field(p, command)
    tail = p.tokens[i].raw
    if _key(p, i, keys) or tail == "," or tail in _COMPARISONS or i == p.pos and tail in _ARITHMETIC:
        _issue(p, "Unexpected option in " + command, i)
    no_extra_field(p, command)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            if not arg.arguments:
                continue
            value, = arg.arguments
            if arg.kind == "DEFAULT_DENSITY":
                if node.arguments[0].kind != "VCMP SUFFIX":
                    v.error("semantic.directive.argument_shape", "DEFAULT_DENSITY requires VCMP", arg)
                elif not 0 <= value.value <= 1:
                    v.error("semantic.directive.invalid_value", "Expected a density between 0 and 1", value)
                continue
        else:
            value = arg
        if isinstance(value, ast.StringLiteral) and not value.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", value)
