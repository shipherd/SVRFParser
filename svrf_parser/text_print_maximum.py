"""Transcript count and per-category text overflow destinations."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .measurement_fields import atom_end, head
from .numeric_expression import constant_number, integral_literal
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEAD = ("TEXT", "PRINT", "MAXIMUM")
HEADS = {HEAD}
_MODES = {"ALL", "HCELL_ONLY", "PRIMARY_ONLY"}
_KEYS = _MODES | {"OVERFLOW"}
_COUNT = "Expected a number or ALL after TEXT PRINT MAXIMUM"
_INVALID = "semantic.directive.invalid_value"
_CODE = "semantic.text_print_maximum."


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if t.type in {T.IDENT, T.NUMBER}:
        end = p._compact_field_end(i, path=True)
        if p.tokens[end-1].raw in {":", "::"}:
            return False
        if end > i+1 and p.tokens[i+1].raw not in {":", "::"}:
            return p._field_definition(i)
    # A group cannot be the count or filename before a prefix operation.
    if directive_scalars.boundary(p, i, field=field and t.raw != "("):
        return True
    op = atom_end(p, i)
    return op is not None and _postfix(p, op)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        elif p.tokens[end].raw in {"+", "-"}:
            end += 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i):
    if not head(p, i, _KEYS) or p._compact_field_end(i, path=True) != i+1:
        return None
    key = p.tokens[i].value
    if not _boundary(p, i, field=True):
        return key
    # A filename can start with an infix word. A mode or new statement is not its RHS.
    if key == "OVERFLOW" and p.tokens[i+1].type == T.IDENT:
        rhs = p._next_non_newline_index(i+2)
        if p._compact_field_end(i+1, path=True) > i+2:
            return key
        if not p._field_starts_statement(i+1) and (head(p, rhs, _KEYS) or p._field_starts_statement(rhs)):
            return key
    return None


def _flag(p, i):
    p.pos = i+1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _limit(p, i):
    if _key(p, i) == "ALL":
        return _flag(p, i)
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or j != i and _boundary(p, j, field=True):
        _issue(p, i, _COUNT)
    p.pos = j+1
    value = p.tokens[j].value
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i)


def _filename(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Unterminated overflow filename")
    if t.type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete overflow filename")
    value = None if _key(p, i) or _boundary(p, i, field=True) else p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a filename after OVERFLOW")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if _boundary(p, i, field=True):
        return node
    node.arguments.append(_limit(p, i))
    i = p._next_non_newline_index()
    while _key(p, i) == "OVERFLOW":
        p.pos = i+1
        values = [_filename(p)]
        j = p._next_non_newline_index()
        if _key(p, j) in _MODES:
            values.append(_flag(p, j))
        node.arguments.append(p._finish_node(ast.GeometryOption("OVERFLOW", values), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after TEXT PRINT MAXIMUM")
    return node


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.NumberLiteral):
            yield "scalar", arg
        elif arg.kind == "OVERFLOW":
            for field in arg.arguments:
                yield "literal", field
        else:
            yield "literal", arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _COUNT, node)
        return
    limit, *destinations = node.arguments
    if isinstance(limit, ast.NumberLiteral):
        count = constant_number(limit, on_error=v.error, require_finite=True)
        # Only a destination without a mode receives the excess over the limit.
        plain = any(len(opt.arguments) == 1 for opt in destinations)
        if count is not None and (not count.is_integer() or not integral_literal(limit)
                                  or count < 0 or count == 0 and not plain):
            v.error(_INVALID, "Expected a positive integer, or zero with a plain OVERFLOW file", limit)
    names, modes = set(), set()
    for index, opt in enumerate(destinations):
        if index >= 4:
            v.error(_INVALID, "At most four OVERFLOW destinations are allowed", opt)
            break
        name = opt.arguments[0]
        text = name.value if isinstance(name, ast.StringLiteral) else name.name
        if not text:
            v.error(_INVALID, "Expected a nonempty overflow filename", name)
        elif text in names:
            v.error(_CODE + "duplicate_filename", "Repeated OVERFLOW filename", name)
        names.add(text)
        mode = opt.arguments[1] if len(opt.arguments) == 2 else None
        key = mode.kind if mode else None
        if key in modes:
            v.error(_CODE + "duplicate_mode", "Repeated OVERFLOW mode", mode or opt)
        modes.add(key)


def finish(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != HEAD:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report(_CODE + "duplicate", "Repeated TEXT PRINT MAXIMUM setting", node)
        seen.add(region)
