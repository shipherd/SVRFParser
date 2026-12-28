"""Process-corner sensitivity selectors and per-layer parameter changes."""

from . import ast
from .command_dictionary import match_tokens
from .dfm_lefdef_limit import _positive_integer
from .exceptions import ParseError
from .lvs_limits import _name_end
from .lvs_netlist_property import _postfix_measure
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_netlist_files import _prefix_operation
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "SENSITIVITY")}
_OFFSETS = {"MASK_OFFSET_X", "MASK_OFFSET_Y"}
_TYPES = _OFFSETS | {"DIELECTRIC_CONSTANT", "ILD", "THICKNESS", "WIDTH"}
_CHANGES = {"PERCENT", "DELTA"}
_KEYS = _CHANGES | {"ON", "REFERENCE", "TEMPERATURE", "VARIATION", "TYPE", "NAME", "MASK"}
_INVALID = "semantic.directive.invalid_value"
_SHAPE = "semantic.directive.argument_shape"


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.type in NAME_PART_TYPES:
        # A dangling qualifier cannot extend into the next row's definition.
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            return False
        if p._field_definition(i):
            return True
        if t.type == T.IDENT and end == i+1 and p._compact_field_end(i) == end:
            # Only a complete MASK SVDB DIRECTORY head starts a directive here.
            statement = match_tokens(p.tokens, i) is not None if t.value == "MASK" else p._field_starts_statement(i)
            if statement:
                return True
    elif t.raw != "(":
        return False
    op = atom_end(p, i)
    if op is None:
        return False
    if _postfix_measure(p, op):
        return True
    if head(p, op, {"COPY", "NET", "WITH"}):
        j = p._next_non_newline_index(op+1)
        if p.tokens[op].value == "COPY":
            return not p._segmenter.can_start_expression_token(p.tokens[j]) or p._field_definition(j)
        if p.tokens[op].value == "NET":
            return p.tokens[j].type == T.STRING and not _prefix_operation(p, op)
        return (head(p, j, {"WIDTH"}) and
                p.tokens[p._next_non_newline_index(j+1)].raw in p._segmenter.config.comparison_symbols)
    # A complete prefix operation owns both its inputs, not the preceding field.
    infix = head(p, op, p._segmenter.config.infix_words) if t.raw == "(" else next_field_infix(p, i)
    return infix and not _prefix_operation(p, op)


def _key(p, i, choices=_KEYS):
    if head(p, i, choices) and p._compact_field_end(i) == i+1 and not _boundary(p, i):
        return p.tokens[i].value
    return None


def _peek(p):
    i = p._next_non_newline_index()
    return i, _key(p, i)


def _issue(p, i, message, *, start=None):
    end = i if start is None else start
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end = _name_end(p, end)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, key):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES or _key(p, i):
        _issue(p, i, key + " requires a name")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    if _boundary(p, i):
        _issue(p, i, key + " requires a name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated sensitivity name")
    if t.type == T.STRING and end == i + 1:
        p.pos = end
        return p._finish_node(ast.StringLiteral(t.value), i)
    p.pos = max(end, p._compact_field_end(i))
    return p._finish_node(ast.TraceName("".join(t.raw for t in p.tokens[i:p.pos])), i)


def _number(p, key):
    start = p._next_non_newline_index()
    grouped = not _boundary(p, start) and p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    sign = p.tokens[i].raw
    j = p._next_non_newline_index(i + 1) if sign in {"+", "-"} else i
    if p.tokens[j].type != T.NUMBER or _boundary(p, j):
        _issue(p, i, key + " requires a number", start=start)
    if p.tokens[j+1].raw in {":", "::"}:
        _issue(p, j+1, key + " requires a number", start=start)
    p.pos = j + 1
    value = p.tokens[j].value
    number = p._finish_node(ast.NumberLiteral(-value if sign == "-" else value), i)
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after " + key, start=start)
    return number


def _option(p, start, key):
    p.pos = start + 1
    i = p._next_non_newline_index()
    if key in {"ON", "TEMPERATURE"}:
        values = []
    elif key == "TYPE":
        parameter = _key(p, i, _TYPES)
        if not parameter:
            _issue(p, i, "Expected a sensitivity parameter")
        p.pos = i + 1
        values = [p._finish_node(ast.GeometryOption(parameter, []), i)]
    elif key in {"REFERENCE", "NAME"}:
        values = [_name(p, i, key)]
    else:
        values = [_number(p, key)]
    return p._finish_node(ast.GeometryOption(key, values), start)


def _variation(p, start):
    fields = [_name(p, p._next_non_newline_index(start+1), "VARIATION")]
    i, key = _peek(p)
    # NAME can precede the first TYPE. Each further TYPE starts a fresh set of fields.
    named = key == "NAME"
    if named:
        fields.append(_option(p, i, key))
        i, key = _peek(p)
    while True:
        for expected in ("TYPE", "NAME", "MASK"):
            if key == expected and not (named and key == "NAME"):
                fields.append(_option(p, i, key))
                i, key = _peek(p)
        if key in _CHANGES:
            fields.append(_option(p, i, key))
            i, key = _peek(p)
        if key != "TYPE":
            break
        named = False
    return p._finish_node(ast.GeometryOption("VARIATION", fields), start)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i, key = _peek(p)
    if key == "ON":
        args = [_option(p, i, "ON")]
        i = p._next_non_newline_index()
    else:
        args = []
        for expected in ("REFERENCE", "TEMPERATURE"):
            if key == expected:
                args.append(_option(p, i, key))
                i, key = _peek(p)
        if key != "VARIATION":
            _issue(p, i, "Expected VARIATION in PEX SENSITIVITY")
        while key == "VARIATION":
            args.append(_variation(p, i))
            i, key = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX SENSITIVITY")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for option in node.arguments:
        parameter = None
        for field in option.arguments:
            if isinstance(field, ast.GeometryOption):
                value, = field.arguments
                if field.kind == "TYPE":
                    parameter = value.kind
                elif field.kind == "MASK":
                    if parameter not in _OFFSETS:
                        v.error(_SHAPE, "MASK requires a mask offset parameter", field)
                    if not _positive_integer(value):
                        v.error(_INVALID, "Expected a positive integer mask ID", value)
                elif field.kind == "DELTA" and parameter == "ILD":
                    v.error(_SHAPE, "ILD does not accept DELTA", field)
            else:
                value = field
            if isinstance(value, ast.StringLiteral) and not value.value:
                v.error(_INVALID, "Expected a nonempty sensitivity name", value)
