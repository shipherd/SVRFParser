"""LVS hierarchy report destination, grouping and expanded-cell count."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .numeric_expression import constant_number, integral_literal
from .pex_netlist_files import _missing_env_name, _prefix_operation
from .pex_probe_file import _boundary as _path_boundary
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("LVS", "HCELL", "REPORT")}
_OPTIONS = {"BY", "WITH"}
_GROUPS = {"HCELL", "REJECTION"}


def _key(p, i, choices):
    return (head(p, i, choices) and p._compact_field_end(i, path=True) == i+1
            and not (next_field_infix(p, i) and not _prefix_operation(p, i+1)))


def _prefix_width(p, op):
    # A prefix WITH WIDTH supplies its own layer before the comparison.
    if not head(p, op, {"WITH"}):
        return False
    kind, _, end = p._segmenter.expression_head(op)
    if kind != "width":
        return False
    tail = atom_end(p, p._next_non_newline_index(end))
    return tail is not None and p.tokens[p._next_non_newline_index(tail)].raw in p._segmenter.config.comparison_symbols


def _boundary(p, i, *, field=False):
    # WITH can also start a layer operation, but not with an arbitrary suffix.
    if _key(p, i, {"WITH"}):
        return p._segmenter.expression_head(i)[0] not in {None, "primary"}
    if p.tokens[i].raw == "[":
        return head(p, p._next_non_newline_index(i+1), {"PROPERTY"})
    if field and p.tokens[i].type in {T.IDENT, T.NUMBER, T.STRING}:
        op = atom_end(p, i)
        if op is not None and _prefix_width(p, op):
            return False
    return _path_boundary(p, i, field=field)


def _group(p, i):
    if not _key(p, i, _GROUPS):
        return False
    if p.tokens[i].value == "REJECTION":
        return True
    # Leave an independent HCELL mapping intact after a dangling BY.
    j = p._next_non_newline_index(i+1)
    for _ in range(2):
        if p.tokens[j].type not in {T.IDENT, T.STRING} or _boundary(p, j) or head(p, j, _OPTIONS):
            return True
        j = p._next_non_newline_index(p._compact_field_end(j, path=True))
    return not _boundary(p, j)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, field=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        elif p.tokens[end].raw in {"+", "-"}:
            end += 1  # A dangling sign is not a path prefix for the next statement.
        elif _key(p, end, {"BY"}):
            target = p._next_non_newline_index(end+1)
            end = target+1 if _group(p, target) else target
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _filename(p, i):
    t = p.tokens[i]
    if t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Unterminated HCELL report filename")
    if t.type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete HCELL report filename")
    value = None if _key(p, i, _OPTIONS) else p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected an HCELL report filename")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def _threshold_group(p, j):
    # Only a single grouped number can take precedence over a layer expression.
    if p.tokens[j].type != T.NUMBER:
        return False
    close = p._next_non_newline_index(j+1)
    if p.tokens[close].raw != ")":
        return False
    op = close+1
    if (p._field_definition(op) or head(p, op, {"BY"})
            or head(p, op, {"WITH"}) and not _boundary(p, op)):
        return True
    if head(p, op, {"COPY", "AREA", "LENGTH", "PERIMETER"}):
        return atom_end(p, p._next_non_newline_index(op+1)) is not None
    return _prefix_width(p, op) or _prefix_operation(p, op)


def _threshold(p):
    start = p._next_non_newline_index()
    # The formatter groups a negative option operand.
    grouped = p.tokens[start].raw == "("
    i = p._next_non_newline_index(start+1) if grouped else start
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i+1) if sign in {"+", "-"} else i
    if grouped and p._segmenter.starts_infix_line(start) and not _threshold_group(p, j):
        _issue(p, start, "Expected a numeric threshold after WITH EXPANDED")
    if p.tokens[j].type != T.NUMBER or _boundary(p, j, field=True):
        _issue(p, i, "Expected a numeric threshold after WITH EXPANDED")
    p.pos = j+1
    value = p.tokens[j].value
    number = p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i)
    if grouped:
        if not p._take_field_token(T.SYMBOL, ")"):
            _issue(p, p._next_non_newline_index(), "Expected ')' after HCELL report threshold")
        p._finish_node(number, start)
    return number


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if _boundary(p, i, field=True):
        return node
    node.arguments.append(_filename(p, i))
    i = p._next_non_newline_index()
    if _key(p, i, {"BY"}):
        j = p._next_non_newline_index(i+1)
        if not _group(p, j):
            _issue(p, j, "Expected REJECTION or HCELL after BY")
        p.pos = j+1
        node.arguments.append(p._finish_node(ast.GeometryOption("BY " + p.tokens[j].value, []), i))
        i = p._next_non_newline_index()
    if _key(p, i, {"WITH"}) and not _boundary(p, i):
        j = p._next_non_newline_index(i+1)
        if not head(p, j, {"EXPANDED"}):
            _issue(p, j, "Expected EXPANDED after WITH")
        p.pos = j+1
        threshold = _threshold(p)
        node.arguments.append(p._finish_node(ast.GeometryOption("WITH EXPANDED", [threshold]), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after LVS HCELL REPORT")
    return node


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption) and arg.kind == "WITH EXPANDED":
            yield "scalar", arg.arguments[0]
        else:
            yield "literal", arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an HCELL report filename", node)
        return
    name = node.arguments[0]
    path = name.value if isinstance(name, ast.StringLiteral) else name.name
    if not path:
        v.error("semantic.directive.invalid_value", "Expected a nonempty HCELL report filename", name)
    elif _missing_env_name(path):
        v.error("semantic.directive.invalid_value", "Expected an environment variable name in HCELL report filename", name)
    for role, arg in fields(node):
        if role == "scalar":
            x = constant_number(arg)
            if x is None or x <= 0 or not x.is_integer() or not integral_literal(arg):
                v.error("semantic.directive.invalid_value", "Expected a positive integer threshold", arg)
