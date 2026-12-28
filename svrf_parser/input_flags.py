"""Warnings for input geometry, before layer operations."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES
from .numeric_expression import constant_number, integral_literal
from .pex_net_selectors import _boundary as _statement, _name_end
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


NONSIMPLE = ("FLAG", "NONSIMPLE")
PATH = (*NONSIMPLE, "PATH")
_LIST = {("FLAG", "ACUTE"), ("FLAG", "SKEW")}
HEADS = _LIST | {("FLAG", "ANGLED"), ("FLAG", "OFFGRID"), NONSIMPLE}
_MODES = {"YES", "NO"}
_LIMIT = "MAXIMUM WARNINGS"
_COUNT = "Expected a warning count or ALL"
_MODE = "Expected YES or NO"


def _operand(p, i):
    # Keep the left input of an infix expression, but allow a prefix operation
    # with both its operands to follow a complete option.
    return not next_field_infix(p, i) or _prefix_operation(p, i+1)


def _postfix_input(p, i):
    if p.tokens[i].type == T.NUMBER:
        op = i + 1
    elif p.tokens[i].raw == "(":
        op = atom_end(p, i)
    else:
        return False
    if op is None or p.tokens[op].type != T.IDENT:
        return False
    arg = p._next_non_newline_index(op+1)
    if head(p, op, {"COPY"}):
        end = arg
    elif head(p, op, {"NET"}):
        end = atom_end(p, arg)
    else:
        if not (head(p, op, {"SIZE"}) and head(p, arg, {"BY"})):
            if head(p, op, {"WITH"}) and head(p, arg, {"WIDTH"}):
                arg = p._next_non_newline_index(arg+1)
            elif not head(p, op, p._segmenter.config.measurement_ops):
                return False
            if p.tokens[arg].raw not in p._segmenter.config.comparison_symbols:
                return False
        end = scalar_end(p, p._next_non_newline_index(arg+1), _statement)
    # A prefix operation may put its own layer expression after the bound.
    if end is None:
        return False
    j = p._next_non_newline_index(end)
    return (p.tokens[j].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or p.tokens[j].raw == "}"
            or p._field_definition(j) or p._starts_line_statement_at(j) and p.tokens[j+1].type in NAME_PART_TYPES)


def _polygon(p, i, *, extension=False):
    if not head(p, i, {"POLYGON"}) or next_field_infix(p, i):
        return False
    # POLYGON with coordinates is a separate statement.
    j = p._next_non_newline_index(i+1)
    if head(p, j, _MODES) or _statement(p, j):
        return True
    # A lone malformed switch cannot supply the coordinates of a polygon.
    if extension and p.tokens[j].type in NAME_PART_TYPES:
        end = _name_end(p, j)
        return p.tokens[end].raw in {":", "::"} or _statement(p, p._next_non_newline_index(end))
    return False


def _boundary(p, i):
    return (_statement(p, i) and not _polygon(p, i)) or _postfix_input(p, i)


def _issue(p, i, message):
    # The error site belongs to the flag even when WARNINGS precedes a prefix AND.
    end = i
    while True:
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
        if _boundary(p, end):
            break
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _second(p, i, word):
    j = p._next_non_newline_index(i+1)
    if not head(p, j, {word}) or not _operand(p, j):
        _issue(p, i if _boundary(p, j) else j, "Expected " + word + " after " + p.tokens[i].value)
    return j


def _count(p, warnings):
    i = p._next_non_newline_index(warnings+1)
    if head(p, i, {"ALL"}) and _operand(p, i):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("ALL", []), i)
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if (p.tokens[j].type != T.NUMBER or p.tokens[j+1].raw in {":", "::"}
            or p._field_definition(j) or not _operand(p, j) or _postfix_input(p, j)):
        _issue(p, warnings if _boundary(p, i) else i, _COUNT)
    p.pos = j + 1
    value = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    key = tuple(words)
    args = []
    i = p._next_non_newline_index()
    if key == NONSIMPLE and _polygon(p, i, extension=True):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("POLYGON", []), i))
        i = p._next_non_newline_index()
    if not head(p, i, _MODES) or not _operand(p, i):
        if not _boundary(p, i):
            _issue(p, i, _MODE)
        return ast.Directive(words, args, **p._loc(start))
    mode = p.tokens[i].value
    p.pos = i + 1
    args.append(p._finish_node(ast.GeometryOption(mode, []), i))
    i = p._next_non_newline_index()
    if mode == "YES" and key != NONSIMPLE:
        if head(p, i, {"MAXIMUM"}) and not next_field_infix(p, i):
            count = _count(p, _second(p, i, "WARNINGS"))
            args.append(p._finish_node(ast.GeometryOption(_LIMIT, [count]), i))
            i = p._next_non_newline_index()
        if key in _LIST and head(p, i, {"LIST"}) and not next_field_infix(p, i):
            p.pos = _second(p, i, "ALL") + 1
            args.append(p._finish_node(ast.GeometryOption("LIST ALL", []), i))
            i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected option after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        if option.kind == _LIMIT:
            value, = option.arguments
            yield ("scalar" if isinstance(value, ast.NumberLiteral) else "literal"), value
        else:
            yield "literal", option


def validate(v, node, scope):
    if not node.arguments or node.arguments[-1].kind == "POLYGON":
        v.error("semantic.directive.missing_argument", _MODE, node)
        return
    for role, field in fields(node):
        if role == "scalar":
            count = constant_number(field)
            if count is None or count <= 0 or not count.is_integer() or not integral_literal(field):
                v.error("semantic.directive.invalid_value", "Expected a positive integer warning count", field)


def finish(v, statements):
    seen = {key: set() for key in HEADS | {PATH}}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        key = tuple(node.keywords)
        # PATH retains the closed directive's legacy keyword/argument split.
        if key[:3] == PATH:
            mode = (*key[3:], *node.arguments)
            if len(mode) != 1 or type(mode[0]) is not str or mode[0] not in _MODES:
                continue
            key = PATH
        elif key not in HEADS or not node.arguments or node.arguments[-1].kind == "POLYGON":
            continue
        level = coverage(seen[key], region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.input_flags.duplicate", "Repeated input flag setting", node)
        seen[key].add(region)
