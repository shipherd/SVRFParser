"""Global and per-layer PEX slot handling."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, name_from_span, spelled_name
from .numeric_expression import integral_operand
from .offgrid import layer_type
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "SLOTS", "HANDLING")}
_MODES = {"OFF", "COUNT_THRESHOLD"}
_OPTIONS = ("AREA_RATIO", "SHAPE_FACTOR")
_KEYS = _MODES.union(_OPTIONS)
_INVALID = "semantic.directive.invalid_value"


def _prefix_operation(p, op):
    # A required field followed by "AND A B" ends before AND, but "A AND B"
    # on its own belongs entirely to the following statement.
    if not p._field_starts_statement(op):
        return False
    left = p._next_non_newline_index(op + 1)
    right = atom_end(p, left)
    return (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
            and not p._field_definition(right) and not p._field_starts_statement(right))


def _boundary(p, i, *, value=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and head(p, end, p._segmenter.config.infix_words)
                and not (value and _prefix_operation(p, end)))
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    return next_field_infix(p, i) and not (value and _prefix_operation(p, atom_end(p, i)))


def _name_end(p, i):
    end = i + 1
    if p.tokens[i].type in NAME_PART_TYPES:
        while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
            end += 2
    return end


def _postfix(p, i, *, complete):
    # Postfix measurements take a comparison or BY rather than a second layer.
    op = atom_end(p, i)
    if op is None or not head(p, op, {"ANGLE", "AREA", "LENGTH", "PERIMETER", "SIZE", "NET", "WITH"}):
        return False
    arg = p._next_non_newline_index(op + 1)
    if p.tokens[op].value == "SIZE":
        return head(p, arg, {"BY"})
    if p.tokens[op].value in {"NET", "WITH"}:
        # NET AREA RATIO starts its own operation.
        return complete and not (p.tokens[op].value == "NET" and head(p, arg, {"AREA"})
                                 and head(p, p._next_non_newline_index(arg + 1), {"RATIO"}))
    return p.tokens[arg].raw in p._segmenter.config.comparison_symbols


def _recovery_end(p, end, *, slots):
    # A dangling qualifier must not attach the next row's definition to the bad field.
    while True:
        stop = _name_end(p, end)
        if p.tokens[end].type in NAME_PART_TYPES and p.tokens[stop].raw in {":", "::"}:
            stop += 1
        elif _boundary(p, end, value=slots) or slots and _postfix(p, end, complete=True):
            return end
        elif p.tokens[end].raw == "[":
            stop = (p._segmenter.closing_bracket(end) or end) + 1
        elif slots and p.tokens[end].raw == "(":
            stop = atom_end(p, end) or stop
        end = p._next_non_newline_index(stop)


def _issue(p, i, message, *, slots=False):
    end = _recovery_end(p, i, slots=slots)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Expected a qualified name")
    return i


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return (p.tokens[i].type == T.STRING or head(p, i, _KEYS)
            or _boundary(p, i, value=True) or _postfix(p, i, complete=False))


def _scalar(p, key):
    i = _peek(p)
    end = scalar_end(p, i, _reserved)
    # The expression parser also accepts an operator at the start of a new row.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value", slots=True)
    if p.tokens[i].type == T.IDENT and end == _name_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, key + " requires a numeric value", slots=True)
    try:
        if key == "COUNT_THRESHOLD":
            # Lookahead has checked the operand after each continued sign.
            p.pos = i
            value = p._parse_expression(35, stop_on_newline=False, context="scalar")
        else:
            value = argument(p, _KEYS, key, "a numeric value", numeric=True)
    except ParseError as error:
        # Keep any trailing slot options with the malformed group.
        error.recovery_end = error.recovery_limit = _recovery_end(p, p._next_non_newline_index(end), slots=True)
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i + 1
    values = [] if key == "OFF" else [_scalar(p, key)]
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    if p.tokens[i].type in {T.IDENT, T.STRING} and not head(p, i, _KEYS) and not _boundary(p, i):
        args.append(_name(p, i, _name_end(p, i)))
        i = _peek(p)
    if not head(p, i, _MODES) or _boundary(p, i, value=True):
        _issue(p, i, "Expected OFF or COUNT_THRESHOLD in PEX SLOTS HANDLING", slots=True)
    args.append(_option(p, i))
    i = _peek(p)
    if args[-1].kind == "COUNT_THRESHOLD":
        for key in _OPTIONS:
            if head(p, i, {key}) and not next_field_infix(p, i) and not _postfix(p, i, complete=True):
                args.append(_option(p, i))
                i = _peek(p)
    if not _boundary(p, i) and not _postfix(p, i, complete=True):
        _issue(p, i, "Unexpected field after PEX SLOTS HANDLING", slots=True)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            yield "layer", field
        elif field.arguments:
            yield "scalar", field.arguments[0]


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            name = field.name if isinstance(field, ast.LayerRef) else field.value
            if not name:
                v.error(_INVALID, "Expected a nonempty layer name", field)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)
                if layer_type(v, scope, field) in {"edge", "error", "invalid"}:
                    v.error("semantic.pex.polygon", "Expected a polygon layer", field)
        elif field.arguments:
            value, = field.arguments
            v._validate_value(value, scope, context="scalar")
            count = field.kind == "COUNT_THRESHOLD"
            x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=count)
            if x is None:
                continue
            if count and (x < 0 or not x.is_integer() or not integral_operand(value, lookup)):
                v.error(_INVALID, "COUNT_THRESHOLD must be a nonnegative integer", value)
            elif field.kind == "AREA_RATIO" and not 0 <= x <= 1:
                v.error(_INVALID, "AREA_RATIO must be between 0 and 1", value)
