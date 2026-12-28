"""Case-sensitive replacements and removal switches for PEX XACT NOXREF."""

import re

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "XACT", "NOXREF")}
_OPTIONS = ("INSTANCE_SUFFIX", "NET_PREFIX", "NOPORTS")
_KEYS = {*_OPTIONS, "NONE"}
_REPLACEMENT = re.compile(r"[A-Za-z0-9_$%-]+")


def _prefix_operation(p, op):
    if not p._field_starts_statement(op):
        return False
    # Count inputs after the entire operator, not after just NOT or INSIDE.
    kind, _, end = p._segmenter.expression_head(op)
    right = atom_end(p, p._next_non_newline_index(end if kind else op + 1))
    if right is None:
        return False
    if (p.tokens[right].raw in p._segmenter.config.comparison_symbols
            and (kind in {"selection", "width"} or head(p, op, {"AND"}))):
        return True  # A single input followed by a constraint is complete.
    return (p._segmenter.can_start_expression_token(p.tokens[right])
            and not head(p, right, p._segmenter.config.modifier_starters)
            and not p._field_definition(right) and not p._field_starts_statement(right))


def _postfix(p, i):
    op = atom_end(p, i)
    if op is None or p.tokens[op].type != T.IDENT:
        return False
    if head(p, op, {"SIZE"}):
        return head(p, p._next_non_newline_index(op + 1), {"BY"})
    if (head(p, op, {"AND"})
            and p.tokens[p._next_non_newline_index(op + 1)].raw in p._segmenter.config.comparison_symbols):
        return True
    return directive_scalars.boundary(p, i)


def _field(p, i):
    """Return a keyword, an empty string for an operand, or None at a boundary."""
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return None
    if t.raw == "(":
        return None if _postfix(p, i) else ""
    if t.type not in {T.IDENT, T.NUMBER, T.STRING}:
        return ""
    end = i + 1 if t.type == T.STRING else p._compact_field_end(i, path=True)
    # A dangling qualifier must not join the next definition to this field.
    if p.tokens[end-1].raw in {":", "::"}:
        return ""
    if p._field_definition(i):
        return None
    if end != i + 1:
        return None if next_field_infix(p, i) or _postfix(p, i) else ""
    key = t.value if head(p, i, _KEYS) else ""
    if not key and t.type == T.IDENT and p._field_starts_statement(i):
        return None
    op = i + 1
    # An operator spelling may start a compact replacement such as AND-X or COPY%.
    if (key in {"INSTANCE_SUFFIX", "NET_PREFIX"} and p.tokens[op].type == T.IDENT
            and p._compact_field_end(op, path=True) > op + 1):
        return key
    if next_field_infix(p, i):
        if not _prefix_operation(p, op):
            return None
    elif _postfix(p, i):
        return None
    return key


def _issue(p, i, message):
    end = i
    while _field(p, end) is not None:
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _replacement(p, key):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    field = _field(p, i)
    if field == "NONE":
        p.pos = i + 1
        value = ast.GeometryOption("NONE", [])
    elif field == "" and t.type == T.STRING:
        if not closed_string(t.raw):
            _issue(p, i, "Unterminated replacement string")
        p.pos = i + 1
        value = ast.StringLiteral(t.value)
    elif field == "" and (t.type in {T.IDENT, T.NUMBER} or t.raw in {"-", "$", "%"}):
        end = p._compact_field_end(i, path=True)
        if p.tokens[end-1].raw in {":", "::"}:
            _issue(p, end-1, "Incomplete qualified name")
        p.pos = end
        value = ast.TraceName("".join(part.raw for part in p.tokens[i:end]))
    else:
        _issue(p, i, "Expected a string or NONE after " + key)
    return p._finish_node(value, i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    field = _field(p, i)
    for key in _OPTIONS:
        if field != key:
            continue
        p.pos = i + 1
        values = [] if key == "NOPORTS" else [_replacement(p, key)]
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
        i = p._next_non_newline_index()
        field = _field(p, i)
    if not args:
        _issue(p, i, "Expected INSTANCE_SUFFIX, NET_PREFIX or NOPORTS")
    if field is not None:
        _issue(p, i, "Unexpected field in PEX XACT NOXREF")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        for value in option.arguments:
            if not isinstance(value, ast.GeometryOption):
                yield "literal", value


def validate(v, node, scope):
    for option in node.arguments:
        if not option.arguments or isinstance(option.arguments[0], ast.GeometryOption):
            continue
        value, = option.arguments
        text = value.value if isinstance(value, ast.StringLiteral) else value.name
        if not _REPLACEMENT.fullmatch(text):
            v.error("semantic.directive.invalid_value", "Invalid replacement string", value)
        elif option.kind == "NET_PREFIX" and text[0].isdigit():
            v.error("semantic.directive.invalid_value", "NET_PREFIX cannot start with a digit", value)


def finish(v, statements):
    owners = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        if level := coverage(owners, region):
            (v.error if level == 2 else v.warning)(
                "semantic.pex.duplicate_xact_noxref", "Repeated PEX XACT NOXREF", node)
        owners.add(region)
