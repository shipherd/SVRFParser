"""Virtual fill switch and per-conductor model parameters."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, name_from_span, spelled_name
from .numeric_expression import integral_operand
from .offgrid import layer_type
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T


HEADS = {("PEX", "FILL", "MODEL")}
_KEYS = {"NO"}
_PARAMETERS = ("ratio", "spacing", "width", "type")
_BOOLEANS = PARSER_SPEC.table("prefix_boolean_ops") | {"NOT"}
_PRODUCT = {"*", "/", "%", "^"}
_INVALID = "semantic.directive.invalid_value"


def _prefix_operation(p, op):
    # With two operands of its own, a following AND need not take the last field.
    if not head(p, op, _BOOLEANS):
        return False
    end = atom_end(p, p._next_non_newline_index(op+1))
    return (end is not None and atom_end(p, end) is not None
            and not p._field_definition(end) and not p._field_starts_statement(end))


def _boundary(p, i, *, operand=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and head(p, end, p._segmenter.config.infix_words)
                and (not operand or not _prefix_operation(p, end)))
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i)
            or next_field_infix(p, i) and (not operand or not _prefix_operation(p, atom_end(p, i)))
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _dangling(p, i):
    # A broken qualifier must not borrow a name from the following definition.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = p._next_non_newline_index(i+1)
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                return j
            j = p._next_non_newline_index(j+2)
    return None


def _issue(p, i, message):
    end = i
    while True:
        dangling = _dangling(p, end)
        if dangling is not None:
            end = dangling
        elif _boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    dangling = _dangling(p, i)
    if dangling is not None:
        _issue(p, dangling, "Expected a qualified name")
    return i


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, operand=True)


def _scalar(p, parameter):
    i = _peek(p)
    # Most models are four literals. Avoid scanning a later field's sign as an operator.
    if (p.tokens[i].type == T.NUMBER and p.tokens[p._next_non_newline_index(i+1)].raw not in _PRODUCT
            and not _boundary(p, i, operand=True)):
        p.pos = i+1
        return p._finish_node(ast.NumberLiteral(p.tokens[i].value), i)
    end = scalar_end(p, i, _reserved)
    # Guard a continued product before Pratt can take a following statement as its RHS.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in _PRODUCT:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, "Expected a numeric fill " + parameter)
    if p.tokens[i].type == T.IDENT and end > i+1 and end == atom_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i+1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, "Expected a numeric fill " + parameter)
    # A sign separates positional fields. Sums and differences must be grouped.
    if parameter == "type":
        # The last field has a known end, even if its group is malformed.
        # Allow a continued unary sign before a group as well as a number.
        p.pos = i
        try:
            value = p._parse_expression(36, stop_on_newline=False, context="scalar")
        except ParseError as error:
            error.recovery_end = error.recovery_limit = end
            raise
    else:
        value = argument(p, _KEYS, "PEX FILL MODEL", "a numeric fill " + parameter, numeric=True, bp=36)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = _peek(p)
    switch = head(p, i, _KEYS)
    if p.tokens[i].type not in {T.IDENT, T.STRING} or _boundary(p, i, operand=switch):
        _issue(p, i, "Expected a conductor layer name or NO")
    name_end = atom_end(p, i)
    if name_end == i+1 and switch:
        p.pos = i+1
        args = [p._finish_node(ast.GeometryOption("NO", []), i)]
    else:
        args = [_name(p, i, name_end)]
        args.extend(_scalar(p, parameter) for parameter in _PARAMETERS)
    i = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX FILL MODEL")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for i, arg in enumerate(node.arguments):
        yield ("literal" if isinstance(arg, ast.GeometryOption) else "layer" if i == 0 else "scalar"), arg


def validate(v, node, scope):
    layer, *values = node.arguments
    if isinstance(layer, ast.GeometryOption):
        return
    name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
    if not name:
        v.error(_INVALID, "Expected a nonempty conductor layer name", layer)
    else:
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error("semantic.pex.polygon", "Expected a polygon layer", layer)

    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for key, value in zip(_PARAMETERS, values):
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=key == "type")
        if x is None:
            continue
        if key == "ratio" and not 0 <= x < 1:
            v.error(_INVALID, "Fill ratio must be at least 0 and less than 1", value)
        elif key == "type" and (x < 0 or not x.is_integer() or not integral_operand(value, lookup)):
            v.error(_INVALID, "Expected a nonnegative integer fill type", value)
        elif x < 0:
            v.error(_INVALID, "Expected a nonnegative fill " + key, value)
