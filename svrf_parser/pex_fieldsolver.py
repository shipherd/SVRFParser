"""Fieldsolver boundary conditions, endcap spacing and environment settings."""

import re

from . import ast, pex_cell_array
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, reject_bracket_field, scalar_end
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


BOUNDARY = ("PEX", "FIELDSOLVER", "BOUNDARY")
SPACING = ("PEX", "FIELDSOLVER", "ENDCAP", "SPACING")
ENVIRONMENT = ("PEX", "FIELDSOLVER", "ENVIRONMENT")
HEADS = {BOUNDARY, SPACING, ENVIRONMENT}

_AXES = {"X", "Y"}
_MODES = {"REFLECTIVE", "PERIODIC"}
_LOCATIONS = {"BY_EXTENT", "BY_ENCLOSURE"}
_KEYS = _AXES | _MODES | _LOCATIONS
_SETTING = re.compile(r"[ \t]*[A-Za-z_]\w*[ \t]*=[ \t]*(?:[A-Za-z_][\w.]*|[+-]?\d+)[ \t]*", re.ASCII)
_INVALID = "semantic.directive.invalid_value"


def _fence(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad_field(p, i, message):
    if p.tokens[i].raw == "[":
        p.pos = i
        reject_bracket_field(p, "A fieldsolver directive")
    # Include a repeated clause's wrapped fields, but not the next statement.
    end = i
    while not _fence(p, end):
        if p.tokens[end].type == T.NEWLINE:
            end = p._next_non_newline_index(end)
            t = p.tokens[end]
            if not head(p, end, _KEYS) and t.type not in {T.NUMBER, T.STRING} and t.raw not in {"+", "-"}:
                break
        else:
            end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    # Do not let a dangling qualifier turn the next assignment into a suffix.
    if p.tokens[i].type == T.IDENT:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _bad_field(p, j, "Expected a qualified name in PEX FIELDSOLVER")
            j += 2
    return i


def _choice(p, choices, label):
    i = _peek(p)
    if not head(p, i, choices) or next_field_infix(p, i):
        _bad_field(p, i, "Expected " + label + " in PEX FIELDSOLVER BOUNDARY")
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or _fence(p, i)


def _scalar(p, command, label, *, coordinate=False):
    i = _peek(p)
    # A sign between two coordinates belongs to the second coordinate.
    if coordinate:
        j = i
        while p.tokens[j].raw in {"+", "-", "!", "~"}:
            j = p._next_non_newline_index(j+1)
        missing = _reserved(p, j) or head(p, j, _KEYS) or atom_end(p, j) is None
    else:
        missing = scalar_end(p, i, _reserved) is None
    if missing:
        _bad_field(p, i, command + " requires " + label)
    return argument(p, _KEYS if coordinate else (), command, label, numeric=True, bp=50 if coordinate else 35)


def _boundary(p):
    args = [_choice(p, _AXES, "X or Y"), _choice(p, _MODES, "REFLECTIVE or PERIODIC")]
    i = _peek(p)
    if head(p, i, _LOCATIONS) and not next_field_infix(p, i):
        key = p.tokens[i].value
        p.pos = i + 1
        fields = [_scalar(p, key, label, coordinate=True) for label in ("a minimum", "a maximum")]
        args.append(p._finish_node(ast.GeometryOption(key, fields), i))
    return args


def _environment(p):
    args = []
    while True:
        i = _peek(p)
        t = p.tokens[i]
        if t.type != T.STRING or p._field_definition(i) or next_field_infix(p, i):
            break
        if not closed_string(t.raw):
            _bad_field(p, i, "Unterminated environment setting")
        p.pos = i + 1
        args.append(p._finish_node(ast.StringLiteral(t.value), i))
    if not args:
        _bad_field(p, i, "Expected a quoted environment setting")
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    if tuple(words) == BOUNDARY:
        args = _boundary(p)
    elif tuple(words) == SPACING:
        args = [_scalar(p, command, "a spacing value")]
    else:
        args = _environment(p)
    i = _peek(p)
    if not _fence(p, i):
        _bad_field(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) == ENVIRONMENT:
        for field in args:
            if not _SETTING.fullmatch(field.value):
                v.error(_INVALID, "Expected an environment name assigned a name or integer", field)
        return
    boundary = tuple(node.keywords) == BOUNDARY
    if boundary and len(args) == 2:
        return
    fields = args[2].arguments if boundary else args
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    values = []
    for field in fields:
        v._validate_value(field, scope, context="scalar")
        values.append(constant_number(field, lookup=lookup, on_error=v.error))
    if boundary and args[2].kind == "BY_EXTENT":
        lo, hi = values
        if lo is not None and hi is not None and lo > hi:
            v.error(_INVALID, "Maximum extent is below the minimum", fields[1])


def check_boundaries(v, statements):
    # Check either order without combining declarations in opposite branches.
    arrays = {axis: set() for axis in _AXES}
    boundaries = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or node.keywords[:1] != ["PEX"]:
            continue
        if tuple(node.keywords) == BOUNDARY:
            boundaries.append((node.arguments[0], region, certain))
            continue
        if certain and tuple(node.keywords) == pex_cell_array.HEAD:
            name = node.arguments[0].kind
            if name in arrays:
                arrays[name].add(region)
    for axis, region, certain in boundaries:
        level = coverage(arrays[axis.kind], region)
        if level:
            report = v.error if certain and level == 2 else v.warning
            report("semantic.directive.argument_shape", "BOUNDARY and CELL_ARRAY share an axis", axis)
