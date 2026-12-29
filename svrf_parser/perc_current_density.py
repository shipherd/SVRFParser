"""Default and layer-specific PERC current-density limits."""

from . import ast
from .command_dictionary import STMT_STARTS
from .exceptions import ParseError
from .measurement_fields import head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .rule_groups import closed_string
from .tokens import TokenType as T


CD = ("PERC", "LDL", "CD")
DEFAULT = (*CD, "CONSTRAINT")
HEADS = {CD, DEFAULT}
_KEYS = {"CONSTRAINT", "VALUE"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
            else:
                # Keep the initial program binding with an unterminated body,
                # but leave a following layer assignment or rule untouched.
                first = p._next_non_newline_index(end + 1)
                if p.tokens[first].type == T.IDENT and p.tokens[first+1].raw == "=":
                    rhs = first + 2
                    if (p.tokens[rhs].type == T.NUMBER or p.tokens[rhs].raw == "["
                            or p.tokens[rhs].type == T.IDENT and p.tokens[rhs+1].raw == "("):
                        end = rhs - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name_end(p, i):
    # Check qualifiers before definition lookahead can join the next row.
    end = i + 1
    while p.tokens[end].raw in {":", "::"}:
        if p.tokens[end+1].type not in NAME_PART_TYPES:
            _issue(p, end, "Expected a qualified name")
        end += 2
    return end


def _layer(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or head(p, i, _KEYS):
        _issue(p, i, "Expected a current-density layer")
    end = _name_end(p, i)
    if _boundary(p, i):
        _issue(p, i, "Expected a current-density layer")
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated quoted layer name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        layer = ast.StringLiteral(t.value)
    else:
        name = name_from_span(p.tokens, i, end)
        layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    return p._finish_node(layer, i)


def _number(p):
    # GeometryOption prints a negative literal in parentheses.
    start = p._next_non_newline_index()
    grouped = p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
    if p.tokens[j].type in NAME_PART_TYPES:
        _name_end(p, j)
    if p.tokens[j].type != T.NUMBER or _boundary(p, j):
        _issue(p, i, "VALUE requires a number")
    value = p.tokens[j].value
    p.pos = j + 1
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after VALUE number")
    return p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), start)


def program(p, i):
    close = p._segmenter.closing_bracket(i)
    if close is None or p._next_non_newline_index(i + 1) == close:
        _issue(p, i, "Expected a nonempty bracketed current-density program")
    p.pos = close + 1
    script = ast.TvfScript(content=p._verbatim_tokens(i, p.pos), parse_status="opaque")
    return p._finish_node(script, i)


def _limit(p, i, per_layer):
    if head(p, i, {"VALUE"}) and not next_field_infix(p, i):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("VALUE", [_number(p)]), i)
    if not per_layer:
        _issue(p, i, "Expected VALUE for the default current-density limit")
    if p.tokens[i].raw == "[":
        return program(p, i)
    if head(p, i, {"CMACRO"}) and not next_field_infix(p, i):
        j = p._next_non_newline_index(i + 1)
        if p.tokens[j].type in NAME_PART_TYPES:
            _name_end(p, j)
        if p.tokens[j].type not in NAME_PART_TYPES or _boundary(p, j):
            _issue(p, j, "Expected a program macro name")
        p.pos = i
        call = p._parse_macro_invocation(inline=True, stop_words=_KEYS | STMT_STARTS)
        return p._finish_node(call, i)
    _issue(p, i, "Expected VALUE or a current-density program")


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    # Longest-head matching may have included the start of a qualified name
    # or the next assignment instead of the default constraint keyword.
    if tuple(words) == DEFAULT and (p.tokens[end].raw in {":", "::"} or p._field_definition(end-1)
                                    or next_field_infix(p, end-1)):
        words, end = words[:-1], end - 1
    p.pos = end
    i = p._next_non_newline_index()
    if tuple(words) == CD:
        layer = _layer(p, i)
        i = p._next_non_newline_index()
        if not head(p, i, {"CONSTRAINT"}) or next_field_infix(p, i):
            _issue(p, i, "Expected CONSTRAINT after the current-density layer")
        p.pos = i + 1
        limit = _limit(p, p._next_non_newline_index(), True)
        args = [layer, p._finish_node(ast.GeometryOption("CONSTRAINT", [limit]), i)]
    else:
        args = [_limit(p, i, False)]
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if tuple(node.keywords) == CD:
        layer, constraint = node.arguments
        name = layer.value if isinstance(layer, ast.StringLiteral) else layer.name
        if not name:
            v.error(_INVALID, "Expected a nonempty layer name", layer)
        else:
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        limit, = constraint.arguments
    else:
        limit, = node.arguments
    if isinstance(limit, ast.MacroCall):
        v._validate_macro_reference(limit.name, limit, scope)
    elif isinstance(limit, ast.GeometryOption):
        value, = limit.arguments
        if value.value < 0:
            v.error(_INVALID, "Expected a nonnegative current-density limit", value)
