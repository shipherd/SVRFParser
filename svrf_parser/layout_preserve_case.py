"""Case preservation for layout nets and properties."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


HEADS = {("LAYOUT", "PRESERVE")}
_SELECTORS = {"NET", "PROPERTY"}
_SWITCHES = {"YES", "NO"}
_KEYS = _SELECTORS | _SWITCHES | {"CASE"}


def _net_operation(p, i):
    # Plain NET needs both a layer and a name. A lone operand may instead
    # start the next statement after a truncated selector.
    j = p._next_non_newline_index(i + 1)
    if head(p, j, {"AREA", "INTERACT"}):
        return True
    if head(p, j, _KEYS) or p._field_starts_statement(j):
        return False
    end = atom_end(p, j)
    if end is None:
        return False
    name = p._next_non_newline_index(end)
    return (p.tokens[name].type in NAME_PART_TYPES and not head(p, name, _KEYS)
            and not p._field_starts_statement(name))


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and p.tokens[end].type == T.IDENT
                and p.tokens[end].value in p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    # A trailing qualifier must not join the next row's assignment to this field.
    end = p._compact_field_end(i)
    if p.tokens[end-1].raw in {":", "::"} and p.tokens[end].type == T.NEWLINE:
        return False
    if p._field_definition(i) or next_field_infix(p, i):
        return True
    if t.type != T.IDENT or end != i + 1:
        return False
    return _net_operation(p, i) if t.value == "NET" else p._field_starts_statement(i)


def _error(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is None:
                p.pos = end
                reject_bracket_field(p, "A LAYOUT PRESERVE keyword")
            end = close + 1
        else:
            end = p._compact_field_end(end) if p.tokens[end].type in NAME_PART_TYPES else end + 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    for choices, expected in ((_SELECTORS, None), ({"CASE"}, "CASE"), (_SWITCHES, "YES or NO")):
        i = p._next_non_newline_index()
        if not head(p, i, choices) or _boundary(p, i):
            if expected is None:
                continue
            _error(p, i, "Expected " + expected + " in LAYOUT PRESERVE")
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _error(p, i, "Unexpected field after LAYOUT PRESERVE")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    """All fields are closed keyword choices; only configuration checks remain."""


def finish(v, statements):
    seen = {key: set() for key in _SELECTORS}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        selector = node.arguments[0].kind if len(node.arguments) == 3 else "NET"
        level = coverage(seen[selector], region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.layout_preserve_case.duplicate", "Repeated LAYOUT PRESERVE selector: " + selector, node)
        seen[selector].add(region)
