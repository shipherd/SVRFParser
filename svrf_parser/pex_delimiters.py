"""Delimiter strings for replicated devices and smashed devices or nets."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_netlist_files import _prefix_operation
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {
    ("PEX", "NETLIST", target, "DELIMITER")
    for target in ("REPLICATED_DEVICE", "SMASHED_NET", "SMASHED_DEVICE")
}


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.type in NAME_PART_TYPES:
        # A dangling qualifier must not extend into the next definition.
        op = _name_end(p, i)
        if p.tokens[op].raw in {":", "::"}:
            return False
        if p._field_definition(i) or t.type == T.IDENT and op == i+1 and p._field_starts_statement(i):
            return True
    elif t.raw == "(":
        op = atom_end(p, i)
    else:
        return False
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    seg = p._segmenter
    kind, _, end = seg.expression_head(op)
    word = p.tokens[op].value
    if kind in {"selection", "width"} or word == "COPY":
        arg = p._next_non_newline_index(end if kind else op + 1)
        return not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
    if word == "AND":
        # A polygon count constrains a single layer on either side of AND.
        arg = p._next_non_newline_index(op + 1)
        if p.tokens[arg].raw in seg.config.comparison_symbols:
            return True
        after = atom_end(p, arg)
        if field and after is not None and p.tokens[after].raw in seg.config.comparison_symbols:
            return False
    if t.raw == "(":
        return word in seg.config.infix_words or kind in {"negative", "net_names"}
    # A complete prefix operation leaves the required delimiter in place.
    if kind == "net_names" or next_field_infix(p, i):
        return not field or not _prefix_operation(p, op)
    return False


def _bad_field(p, i, command):
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        reject_bracket_field(p, "The delimiter in " + command)
    end = i
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end += 1
    raise ParseError(command + " requires one delimiter string", t.line, t.col, t,
                     recovery_end=end, recovery_limit=end)


def _check_quote(p, i):
    t = p.tokens[i]
    if t.type == T.STRING and not closed_string(t.raw):
        raise ParseError("Unterminated delimiter string", t.line, t.col, t,
                         recovery_end=i + 1, recovery_limit=i + 1)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    _check_quote(p, i)
    t = p.tokens[i]
    if _boundary(p, i, field=t.type in {T.IDENT, T.STRING}):
        # Keep the missing-argument diagnostic on the head, not the next statement.
        return ast.Directive(words, [], **p._loc(start))
    if t.type not in {T.IDENT, T.STRING}:
        _bad_field(p, i, " ".join(words))
    p.pos = i + 1
    while p.tokens[p.pos].raw in {":", "::"} and p.tokens[p.pos+1].type in NAME_PART_TYPES:
        _check_quote(p, p.pos + 1)
        if p.tokens[p.pos].end_offset != p.tokens[p.pos+1].offset and _boundary(p, p.pos+1):
            break
        p.pos += 2
    if t.type == T.STRING and p.pos == i + 1:
        # Only netlist generation uses the first character for REPLICATED_DEVICE.
        value = ast.StringLiteral(t.value)
    else:
        value = ast.TraceName("".join(part.raw for part in p.tokens[i:p.pos]))
    arg = p._finish_node(value, i)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad_field(p, i, " ".join(words))
    return ast.Directive(words, [arg], **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a delimiter string", node)
        return
    arg = node.arguments[0]
    if isinstance(arg, ast.StringLiteral) and not arg.value:
        v.error("semantic.directive.invalid_value", "Expected a nonempty delimiter", arg)
