"""One-to-one mappings from DEF pins to named SVRF layers."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_net_selectors import _name_end
from .pex_slots import _name as _layer_name
from .preprocessor_guards import compatible, configuration_rows
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "DEF", "PORT", "MAP")}
_BOUNDED = {"AREA", "LENGTH", "PERIMETER", "AND"}
_MODIFIERS = {"CONNECTED", "SINGULAR", "ENDPOINT", "LVSCAREFUL", "BY"}


def _statement_head(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _boundary(p, i, *, final_name=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.type in NAME_PART_TYPES:
        if p.tokens[_name_end(p, i)].raw in {":", "::"}:
            return False
        if p._field_definition(i) or _statement_head(p, i):
            return True
    elif t.raw != "(":
        return False
    op = atom_end(p, i)
    if op is None:
        return False
    comparisons = p._segmenter.config.comparison_symbols
    if head(p, op, _BOUNDED) and p.tokens[p._next_non_newline_index(op + 1)].raw in comparisons:
        return True
    if head(p, op, {"COPY"}):
        arg = p._next_non_newline_index(op + 1)
        return not p._segmenter.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
    if t.raw == "(" and head(p, op, p._segmenter.config.infix_words):
        return True
    kind, _, end = p._segmenter.expression_head(op)
    if not next_field_infix(p, i) and not (head(p, op, {"NET", "WITH"}) and kind not in {None, "primary"}):
        return False
    # Count inputs after the entire operator. In "A NOT INSIDE B", A belongs
    # to the operation; before "NOT INSIDE B C" it can finish the mapping.
    left = p._next_non_newline_index(end if kind else op + 1)
    if kind == "width":
        return p.tokens[left].raw in comparisons
    if not final_name or not p._field_starts_statement(op) or _statement_head(p, left):
        return True
    right = atom_end(p, left)
    if right is not None and p.tokens[op].value == "AND" and p.tokens[right].raw in comparisons:
        return False  # A polygon-count AND has only one input.
    return (right is None or atom_end(p, right) is None or p._field_definition(right)
            or _statement_head(p, right) or head(p, right, _MODIFIERS))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _operand(p, *, layer):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    end = _name_end(p, i) if t.type in {T.IDENT, T.STRING} else i
    if end != i and p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name in PEX DEF PORT MAP")
    if end == i or _boundary(p, i, final_name=layer):
        expected = "an SVRF layer name" if layer else "a DEF pin name"
        _issue(p, i, "Expected " + expected + " in PEX DEF PORT MAP")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name in PEX DEF PORT MAP")
    if layer or (t.type == T.STRING and end == i + 1):
        return _layer_name(p, i, end)
    p.pos = end
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    pin = _operand(p, layer=False)
    layer = _operand(p, layer=True)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX DEF PORT MAP")
    return ast.Directive(words, [pin, layer], **p._loc(start))


def fields(node):
    pin, layer = node.arguments
    yield "literal", pin
    yield "layer", layer


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    pin, layer = node.arguments
    if not _text(pin):
        v.error("semantic.directive.invalid_value", "Expected a nonempty DEF pin name", pin)
    if not _text(layer):
        v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
    else:
        v._warn_unknown_layer("semantic.reference.undefined", _text(layer), layer, scope, named=True)


def finish(v, statements):
    pins, layers = {}, {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        pin, layer = node.arguments
        for arg, table, key, code in (
            (pin, pins, _text(pin), "duplicate_def_pin"),
            (layer, layers, ascii_name_key(_text(layer)), "duplicate_svrf_layer"),
        ):
            if not key:
                continue
            owners = table.setdefault(key, set())
            if any(compatible(owner, region) for owner in owners):
                v.error("semantic.pex." + code, "Name already mapped by PEX DEF PORT MAP", arg)
            owners.add(region)
