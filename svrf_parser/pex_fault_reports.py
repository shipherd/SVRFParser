"""PEX open and short report filenames and optional switches."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_netlist_files import _missing_env_name
from .pex_probe_file import _boundary as _file_boundary
from .rule_groups import closed_string
from .tokens import TokenType as T


SHORTS = ("PEX", "REPORT", "SHORTS")
OPENS = ("PEX", "REPORT", "OPENS")
_FLAGS = {SHORTS: ("MINSPACING",), OPENS: ("WEAKCONNECTIONS", "CREATESHORTS")}
HEADS = set(_FLAGS)
_MODES = {"YES", "NO"}


def _keyword(p, i, choices):
    # A keyword can also be the first component of a compact filename.
    return head(p, i, choices) and p._compact_field_end(i, path=True) == i + 1


def _boundary(p, i, *, field=False):
    # Compact paths stop at a quote, but a qualified definition can continue.
    if p.tokens[i].type in NAME_PART_TYPES:
        if p.tokens[i+1].raw in {":", "::"}:
            end = p._compact_field_end(i, path=True)
            if (p.tokens[end-1].raw in {":", "::"} and p.tokens[end].type == T.STRING
                    and p.tokens[end-1].end_offset == p.tokens[end].offset):
                return p._field_definition(i) or next_field_infix(p, i)
        op = atom_end(p, i)
        if op is not None and head(p, op, {"COPY"}):
            return directive_scalars.boundary(p, i, field=field)
    return _file_boundary(p, i, field=field)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, field=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    flags = _FLAGS[tuple(words)]
    i = p._next_non_newline_index()
    if _boundary(p, i, field=True):
        return ast.Directive(words, [], **p._loc(start))
    t = p.tokens[i]
    if t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Unterminated report filename")
    if t.type != T.STRING:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete report filename")
    value = None if _keyword(p, i, flags) else p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a report filename")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    args = [p._finish_node(name, i)]

    i = p._next_non_newline_index()
    for key in flags:
        if not _keyword(p, i, {key}) or _boundary(p, i, field=True):
            continue
        j = p._next_non_newline_index(i + 1)
        if not _keyword(p, j, _MODES) or _boundary(p, j, field=True):
            _issue(p, j, "Expected YES or NO after " + key)
        p.pos = j + 1
        mode = p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j)
        args.append(p._finish_node(ast.GeometryOption(key, [mode]), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg.arguments[0] if isinstance(arg, ast.GeometryOption) else arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a report filename", node)
        return
    name = node.arguments[0]
    path = name.value if isinstance(name, ast.StringLiteral) else name.name
    if not path:
        v.error("semantic.directive.invalid_value", "Expected a nonempty report filename", name)
    elif _missing_env_name(path):
        v.error("semantic.directive.invalid_value", "Expected an environment variable name in report filename", name)
