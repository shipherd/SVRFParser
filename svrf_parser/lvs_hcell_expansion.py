"""Automatic hierarchy expansion and its optional report."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T

HEADS = {("LVS", "AUTO", "EXPAND")}
_CELLS = {"HCELL", "HCELLS"}
_MODES = {"ALL", "NONE", "PRESET"}
_KEYS = _MODES | {"FILL", "NO_MC", "REPORT"}


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.raw == "(" and p._segmenter.starts_infix_line(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _dangling(p, i):
    # Name lookahead normally crosses a newline after a qualifier.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                return j
            j += 2
    return None


def _bad_field(p, i, message):
    # Keep wrapped options and bracket contents out of the following statement.
    end = i
    while True:
        dangling = _dangling(p, end)
        if dangling is not None:
            end = dangling + 1
        elif _boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            end = (end if close is None else close) + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = atom_end(p, end) or end + 1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    dangling = _dangling(p, i)
    if dangling is not None:
        _bad_field(p, dangling, "Incomplete qualified name in LVS AUTO EXPAND")
    return i


def _mapping(p, i):
    # HCELL can start a separate pair of cell names after an incomplete head.
    for _ in range(2):
        if (p.tokens[i].type not in {T.IDENT, T.STRING} or head(p, i, _KEYS)
                or _boundary(p, i) or _dangling(p, i) is not None):
            return False
        end = atom_end(p, i)
        if end is None:
            return False
        i = p._next_non_newline_index(end)
    return _boundary(p, i)


def _option(p, choices):
    i = _peek(p)
    if not head(p, i, choices) or next_field_infix(p, i):
        return None
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _choice(p, *, report=False):
    mode = _option(p, _MODES)
    if mode is not None:
        return mode
    start = _peek(p)
    # The option formatter groups negative report thresholds.
    grouped = report and not _boundary(p, start) and p._take_field_token(T.SYMBOL, "(")
    i = _peek(p)
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or _boundary(p, j):
        _bad_field(p, i, "Expected ALL, NONE, PRESET or a threshold")
    value = p.tokens[j].value
    p.pos = j + 1
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _bad_field(p, _peek(p), "Expected ')' after report threshold")
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), start)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = _peek(p)
    if (not head(p, i, _CELLS) or next_field_infix(p, i)
            or p.tokens[i].value == "HCELL" and _mapping(p, p._next_non_newline_index(i+1))):
        _bad_field(p, i, "Expected HCELL or HCELLS after LVS AUTO EXPAND")
    p.pos = i + 1
    cells = p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)
    args = [cells, _choice(p)]
    i = _peek(p)
    if head(p, i, {"FILL"}) and not next_field_infix(p, i):
        p.pos = i + 1
        flag = _option(p, {"NO_MC"})
        args.append(p._finish_node(ast.GeometryOption("FILL", [flag] if flag else []), i))
        i = _peek(p)
    if head(p, i, {"REPORT"}) and not next_field_infix(p, i):
        p.pos = i + 1
        fields = [_choice(p, report=True)]
        fill = _option(p, {"FILL"})
        if fill is not None:
            fields.append(fill)
        args.append(p._finish_node(ast.GeometryOption("REPORT", fields), i))
        i = _peek(p)
    if not _boundary(p, i):
        _bad_field(p, i, "Unexpected field after LVS AUTO EXPAND")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for arg in node.arguments[1:]:
        if isinstance(arg, ast.GeometryOption) and arg.kind == "REPORT":
            arg = arg.arguments[0]
        if isinstance(arg, ast.NumberLiteral) and not 0 < arg.value < 100:
            v.error("semantic.directive.invalid_value", "Expected a threshold strictly between 0 and 100", arg)


def finish(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.lvs_hcell_expansion.duplicate", "Repeated LVS AUTO EXPAND", node)
        seen.add(region)
