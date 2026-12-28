"""Minimum-capacitance and resistance-only PEX reduction controls."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


MINCAP = ("PEX", "REDUCE", "MINCAP")
RONLY = ("PEX", "REDUCE", "RONLY")
HEADS = {MINCAP, RONLY}
_CAP_MODES = {"COMBINE", "REMOVE"}
_CAP_KEYS = _CAP_MODES | {"NO"}
_RES_MODES = {"SPARSIFY", "AGGRESSIVE"}


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if op is None or not head(p, op, p._segmenter.config.infix_words):
            return False
    elif next_field_infix(p, i):
        op = atom_end(p, i)
    else:
        return False
    # Keep an infix operation intact, but allow a field before a prefix AND A B.
    if field and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op + 1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    # A trailing qualifier must not pull the next row's definition into this field.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _issue(p, j, "Incomplete qualified name in PEX REDUCE")
            j += 2
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _CAP_KEYS) or _boundary(p, i, field=True)


def _threshold(p, i):
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, "MINCAP requires a numeric threshold")
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, "MINCAP requires a numeric threshold")
    value = argument(p, _CAP_KEYS, "MINCAP", "a numeric threshold", numeric=True)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _flag(p, i):
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    if tuple(words) == MINCAP:
        if not head(p, i, _CAP_MODES) or _boundary(p, i):
            _issue(p, i, "Expected COMBINE or REMOVE in PEX REDUCE MINCAP")
        args.append(_flag(p, i))
        i = _peek(p)
        if args[0].kind == "REMOVE" and head(p, i, {"NO"}) and not _boundary(p, i, field=True):
            args.append(_flag(p, i))
        else:
            args.append(_threshold(p, i))
        i = _peek(p)
    elif head(p, i, _RES_MODES) and not _boundary(p, i, field=True):
        args.append(_flag(p, i))
        i = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    if len(node.arguments) == 2 and not isinstance(node.arguments[1], ast.GeometryOption):
        yield "scalar", node.arguments[1]


def validate(v, node, scope):
    for role, value in fields(node):
        v._validate_value(value, scope, context=role)
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(value, lookup=lookup, on_error=v.error)
        if x is not None and x <= 0:
            v.error("semantic.directive.invalid_value", "MINCAP requires a positive capacitance", value)
