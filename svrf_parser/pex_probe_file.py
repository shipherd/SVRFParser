"""PEX probe file references and optional probe handling flags."""

from . import ast, directional_sizing, push
from .exceptions import ParseError
from .lvs_netlist_property import _postfix_measure
from .measurement_fields import atom_end, head, next_field_infix
from .pex_netlist_files import _boundary as _netlist_boundary, _missing_env_name, _prefix_operation
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "PROBE", "FILE")}
_FLAGS = ("PROTECT", "PROBEPORT")


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        return p._segmenter.starts_infix_line(i)
    if t.type not in {T.IDENT, T.STRING, T.NUMBER}:
        return False
    end = p._compact_field_end(i, path=True)
    # Don't join a dangling qualifier to an independent definition.
    if p.tokens[end - 1].raw in {":", "::"}:
        return False
    if p._field_definition(i) or t.type == T.IDENT and end == i + 1 and p._field_starts_statement(i):
        return True
    op = atom_end(p, i)
    if op is None:
        return False
    if _postfix_measure(p, op):
        return True
    # A filename or flag can precede a complete prefix operation on the same row.
    if next_field_infix(p, i) or (head(p, op, {"NET", "WITH"})
                                 and p._segmenter.expression_head(op)[0] not in {None, "primary"}):
        return not field or not _prefix_operation(p, op)
    return False


def _probe_boundary(p, i, *, field=False):
    # Keep the narrower _boundary contract for other file directives.
    if p.tokens[i].type not in {T.IDENT, T.STRING, T.NUMBER}:
        return _boundary(p, i)
    if p.tokens[p._compact_field_end(i, path=True) - 1].raw in {":", "::"}:
        return False
    if _netlist_boundary(p, i, filename=field):
        return True

    # A complete statement head takes precedence over an operator inside it.
    op = atom_end(p, i)
    if op is None or p.tokens[op].type != T.IDENT:
        return False
    if (_postfix_measure(p, op) or push.primary_at(p, op, left=True) is not None
            or directional_sizing.primary_at(p, op, left=True) is not None):
        return True
    if head(p, op, {"CONVEX", "EXPAND"}):
        _, words, end = p._segmenter.expression_head(op)
        if words == ("EXPAND", "EDGE"):
            return head(p, p._next_non_newline_index(end), {"BY"})
        if words == ("CONVEX", "EDGE"):
            return p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols
    return False


def _issue(p, i, message):
    end = i
    while not _probe_boundary(p, end, field=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _flag(p, i):
    # A keyword at the start of a compact path is part of the filename.
    if head(p, i, _FLAGS) and p._compact_field_end(i, path=True) == i + 1:
        return p.tokens[i].value
    return None


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete probe filename")
    if _probe_boundary(p, i, field=True):
        return ast.Directive(words, [], **p._loc(start))
    if t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Unterminated probe filename")
    value = None if _flag(p, i) else p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a probe filename")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    args = [p._finish_node(name, i)]
    i = p._next_non_newline_index()
    for flag in _FLAGS:
        if _flag(p, i) == flag and not _probe_boundary(p, i, field=True):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(flag, []), i))
            i = p._next_non_newline_index()
    if not _probe_boundary(p, i):
        _issue(p, i, "Unexpected field after PEX PROBE FILE")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a probe filename", node)
        return
    name = node.arguments[0]
    path = name.value if isinstance(name, ast.StringLiteral) else name.name
    if not path:
        v.error("semantic.directive.invalid_value", "Expected a nonempty probe filename", name)
    elif _missing_env_name(path):
        v.error("semantic.directive.invalid_value", "Expected an environment variable name in probe filename", name)
