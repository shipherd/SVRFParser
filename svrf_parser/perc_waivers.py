"""Topological PERC waiver input and administrative comments."""

import re

from . import ast, layer_fields
from .exceptions import ParseError
from .layout_input_layers import _postfix
from .layout_inputs import _input_name_end
from .measurement_fields import atom_end, head, next_field_infix
from .rule_groups import closed_string
from .symbol_availability import Availability
from .tokens import TokenType as T


PATH = ("PERC", "WAIVER", "PATH")
COMMENT = ("PERC", "WAIVER", "COMMENT")
HEADS = {PATH, COMMENT}
_KEYS = {"ABORT", "UNWAIVABLE"}
_REFERENCE = re.compile(r"(?<!\\)\^([^ ^\\]+)")
_INVALID = "semantic.directive.invalid_value"


def _operation(p, i, required=False):
    grouped = p.tokens[i].raw == "("
    if not grouped and p.tokens[i].type not in {T.IDENT, T.STRING, T.NUMBER}:
        return False
    end = atom_end(p, i)
    if end is None:
        return False
    if _postfix(p, end):
        return True
    if grouped:
        return layer_fields.boundary(p, i)
    # A complete prefix operation does not take a required field as its left input.
    return next_field_infix(p, i) and (not required or layer_fields.boundary(p, i))


def _boundary(p, i, required=False):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or _operation(p, i, required)
            or t.type == T.IDENT and p._field_starts_statement(i)
            and p._compact_field_end(i, path=True) == i + 1)


def _bad_field(p, i, message):
    end = i
    while not _boundary(p, end):
        # Keep a rejected list together, including wrapped literals and options.
        if p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif _key(p, end) == "ABORT":
            tail = p._next_non_newline_index(end + 1)
            end = tail + 1 if _key(p, tail, required=True) == "UNWAIVABLE" else end + 1
        else:
            end = _input_name_end(p, end, path=True) or end + 1
        if p.tokens[end].type == T.NEWLINE:
            tail = p._next_non_newline_index(end)
            if p.tokens[tail].type != T.STRING and not _key(p, tail):
                break
            end = tail
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i, required=False):
    if (head(p, i, _KEYS) and p._compact_field_end(i, path=True) == i + 1
            and not _operation(p, i, required)):
        return p.tokens[i].value
    return None


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    t = p.tokens[i]
    path = tuple(words) == PATH
    if t.type == T.STRING and not closed_string(t.raw):
        _bad_field(p, i, "Unterminated quoted field in " + " ".join(words))
    if path:
        end = _input_name_end(p, i, path=True)
        if end is None or _key(p, i, required=True) or _boundary(p, i, required=True):
            _bad_field(p, i, "Expected a filename in PERC WAIVER PATH")
        p.pos = end
    else:
        if t.type != T.STRING or _boundary(p, i, required=True):
            _bad_field(p, i, "Expected a quoted string in PERC WAIVER COMMENT")
        p.pos = i + 1
    if t.type == T.STRING:
        field = ast.StringLiteral(t.value)
    else:
        field = ast.TraceName("".join(token.raw for token in p.tokens[i:p.pos]))
    args = [p._finish_node(field, i)]

    i = p._next_non_newline_index()
    if path and _key(p, i) == "ABORT":
        p.pos = i + 1
        j = p._next_non_newline_index()
        if _key(p, j, required=True) != "UNWAIVABLE":
            _bad_field(p, j, "Expected UNWAIVABLE after ABORT")
        p.pos = j + 1
        args.append(p._finish_node(ast.GeometryOption("ABORT UNWAIVABLE", []), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _check_reference(v, field, scope, name):
    if not scope.knows_variable(name):
        if v.symbol_table.availability(("variables",), name, scope.branch_path) == Availability.DEFINITE:
            v.error("semantic.variable.before_definition", "Waiver comment precedes its variable declaration",
                    field, metadata={"symbol": name})
        else:
            v.error("semantic.varref.undefined", "Unresolved PERC waiver comment variable", field,
                    metadata={"symbol": name})
        return
    definition = v.symbol_table.variables.get(name)
    if not isinstance(definition, ast.VariableDef) or definition.environment:
        return
    values = definition.values
    if not values or len(values) > 1 and any(not isinstance(x, (ast.StringLiteral, ast.LayerRef)) for x in values):
        v.error(_INVALID, "Expected a scalar or string array in a waiver comment", field,
                metadata={"symbol": name})


def validate(v, node, scope):
    field = node.arguments[0]
    comment = tuple(node.keywords) == COMMENT
    if isinstance(field, ast.StringLiteral) and not field.value:
        v.error(_INVALID, "Expected a nonempty waiver " + ("comment" if comment else "filename"), field)
    if comment:
        # A doubled backslash in source is one backslash in the decoded literal.
        for match in _REFERENCE.finditer(field.value):
            _check_reference(v, field, scope, match[1].upper())
        return

    if scope.lexical_owners:
        return
    if not hasattr(v, "perc_waiver_paths"):
        v.perc_waiver_paths = set()
    status = v.symbol_table.cover(v.perc_waiver_paths, scope.branch_path)
    if status in {Availability.DEFINITE, Availability.CONDITIONAL}:
        report = v.error if status == Availability.DEFINITE else v.warning
        report("semantic.perc_waivers.duplicate_path", "PERC WAIVER PATH may be specified only once", node)
    v.perc_waiver_paths.add(scope.branch_path)
