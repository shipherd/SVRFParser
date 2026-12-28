"""PEX NETLIST UNSHORT DEVICE PINS resistance or disable switch."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEAD = ("PEX", "NETLIST", "UNSHORT", "DEVICE", "PINS")
HEADS = {HEAD}
_SWITCHES = {"NO", "YES"}
_EXPECTED = "Expected a positive resistance or NO"


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _SWITCHES) or _boundary(p, i)


def _resistance(p, i):
    end = scalar_end(p, i, _reserved)
    # Numeric expressions can continue with an operator on the next line.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _bad(p, i, _EXPECTED)
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _bad(p, i, _EXPECTED)
    value = argument(p, _SWITCHES, " ".join(HEAD), "a numeric value", numeric=True)
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end):
    start = p._cur()
    if p._field_definition(end - 1):
        p.pos = end - 1
        _bad(p, p.pos, "Expected PINS after UNSHORT DEVICE")
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        # A dangling qualifier must not join a variable to the next definition.
        if p.tokens[i].type in NAME_PART_TYPES:
            j = i + 1
            while p.tokens[j].raw in {":", "::"}:
                if p.tokens[j+1].type not in NAME_PART_TYPES:
                    _bad(p, j, "Expected a qualified variable name")
                j += 2
        if _boundary(p, i):
            break
        # Retain the legacy arity and invalid YES diagnostics.
        if head(p, i, _SWITCHES):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        else:
            args.append(_resistance(p, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for value in node.arguments:
        yield ("literal" if isinstance(value, ast.GeometryOption) else "scalar"), value


def validate(v, node, scope):
    if len(node.arguments) != 1:
        v.error("semantic.directive.argument_shape", "Expected exactly one resistance or NO", node)
        return
    value, = node.arguments
    if isinstance(value, ast.GeometryOption):
        invalid = value.kind != "NO"
    elif isinstance(value, ast.NumberLiteral):
        x = constant_number(value)
        invalid = x is None or x <= 0
    else:
        v._validate_value(value, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(value, lookup=lookup, on_error=v.error)
        invalid = x is not None and x <= 0
    if invalid:
        v.error("semantic.directive.invalid_value", _EXPECTED, value)
