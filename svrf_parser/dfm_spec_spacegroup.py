"""Ordered spacing rules in a named DFM fill space group."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, name_from_span, spelled_name
from .numeric_expression import integral_operand
from .offgrid import selection_layer_kind
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("DFM", "SPEC", "FILL", "SPACEGROUP")}
_RULES = {"SPACE", "SPACEX", "SPACEY", "SPACEXY"}
_MODES = {"ALL", "KEEP45", "NONE"}
_KEYS = _RULES | _MODES | {
    "EDGE", "DEANGLED", "INTERIOR", "INSIDE", "OUTSIDE", "EXTEND", "BY", "BEVEL", "WRAP", "SPACEGROUP",
}
_CODE = "semantic.dfm_spacegroup."
_BY = {"BY"}


def _key(p):
    i = p._next_non_newline_index()
    if head(p, i, _KEYS) and not next_field_infix(p, i, _BY if p.tokens[i].value in _RULES else _KEYS):
        return p.tokens[i].value
    return None


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and head(p, end, p._segmenter.config.infix_words)
                and not head(p, p._next_non_newline_index(end+1), _BY))
    distance = t.type == T.NUMBER or i and head(p, i-1, _BY)
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i, _KEYS if distance else _BY)):
        return True
    # INSIDE and OUTSIDE can also start independent layer operations.
    if head(p, i, {"INSIDE", "OUTSIDE"}) and head(p, p._next_non_newline_index(i+1), _BY):
        return False
    return t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)


def _issue(p, i, message):
    # Keep malformed wrapped fields together, up to the next independent statement.
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _take(p, word):
    i = p._next_non_newline_index()
    if _key(p) != word:
        _issue(p, i, "Expected " + word + " in DFM SPEC FILL SPACEGROUP")
    p.pos = i + 1
    return i


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _name_end(p, i):
    # A dangling qualifier must not bind to the next row's definition.
    end = i + 1
    if p.tokens[i].type in {T.IDENT, T.STRING}:
        while p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _issue(p, end, "Incomplete qualified name")
            end += 2
    return end


def _reference(p, i, end):
    p.pos = end
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _distance(p, word):
    i = p._next_non_newline_index()
    name = _name_end(p, i)
    end = scalar_end(p, i, _reserved)
    # Check the full arithmetic expression before the Pratt parser claims a wrapped row.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, word + " requires a numeric value")
    if end == name and end > i + 1:
        return _reference(p, i, end)
    quoted = False
    for j in range(i+1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type == T.STRING or head(p, j, _KEYS)) and p.tokens[j-1].raw not in {":", "::"}:
            _issue(p, i, word + " requires a numeric value")
    value = argument(p, _KEYS, word, "a numeric value", numeric=True)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, word, count=0):
    i = _take(p, word)
    if word in {"INSIDE", "OUTSIDE", "EXTEND"}:
        _take(p, "BY")
        word += " BY"
    if word == "DEANGLED":
        j = p._next_non_newline_index()
        mode = _key(p)
        if mode not in _MODES:
            _issue(p, j, "Expected ALL, KEEP45 or NONE after DEANGLED")
        values = [_option(p, mode)]
    else:
        values = [_distance(p, word) for _ in range(count)]
    return p._finish_node(ast.GeometryOption(word, values), i)


def _rule(p, word):
    i = _take(p, word)
    values = []
    width = 2 if word == "SPACEXY" else 1
    if word == "SPACE" and _key(p) == "BEVEL":
        values.append(_option(p, "BEVEL", 1))
        values.append(_distance(p, word))
    else:
        edge = word in {"SPACE", "SPACEXY"} and _key(p) == "EDGE"
        if edge:
            values.append(_option(p, "EDGE"))
        if width == 2 and _key(p) == "DEANGLED":
            values.append(_option(p, "DEANGLED"))
        if _key(p) == "INTERIOR":
            values.append(_option(p, "INTERIOR"))
        if edge and _key(p) == "INSIDE":
            values.append(_option(p, "INSIDE", width))
            values.append(_option(p, "OUTSIDE", width))
        else:
            if width == 2 and _key(p) == "EXTEND":
                values.append(_option(p, "EXTEND", 1))
            values.extend(_distance(p, word) for _ in range(width))
    j = p._next_non_newline_index()
    t = p.tokens[j]
    end = _name_end(p, j)
    if (head(p, j, _KEYS) or _boundary(p, j) or t.type == T.STRING and not t.value
            or t.type not in {T.IDENT, T.STRING, T.NUMBER} and t.raw not in {"(", "$"}):
        _issue(p, j, word + " requires a spacing layer")
    if t.type == T.IDENT or end > j+1:
        layer = _reference(p, j, end)
    else:
        layer = argument(p, _KEYS, word, "a spacing layer", layer=True)
        if (isinstance(layer, ast.StringLiteral) and not layer.value
                or isinstance(layer, ast.LayerRef) and layer.name in _KEYS):
            _issue(p, j, word + " requires a spacing layer")
    values.append(layer)
    return p._finish_node(ast.GeometryOption(word, values), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    name = p.tokens[i]
    if name.type != T.STRING or not name.value or _boundary(p, i):
        _issue(p, i, "Expected a nonempty quoted space group name")
    p.pos = i + 1
    args = [p._finish_node(ast.StringLiteral(name.value), i)]
    while (word := _key(p)) in _RULES:
        args.append(_rule(p, word))
    i = p._next_non_newline_index()
    if len(args) == 1 or not _boundary(p, i):
        _issue(p, i, "Expected a spacing rule in DFM SPEC FILL SPACEGROUP")
    return ast.Directive(words, args, **p._loc(start))


def _scalars(rule):
    for item in rule.arguments[:-1]:
        if not isinstance(item, ast.GeometryOption):
            yield item, False
        elif item.kind != "DEANGLED":
            for value in item.arguments:
                yield value, item.kind == "BEVEL"


def fields(node):
    yield "literal", node.arguments[0]
    for rule in node.arguments[1:]:
        for value, _ in _scalars(rule):
            yield "scalar", value
        yield "layer", rule.arguments[-1]


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for rule in node.arguments[1:]:
        for value, bevel in _scalars(rule):
            v._validate_value(value, scope, context="scalar")
            x = constant_number(value, lookup=lookup, on_error=v.error)
            if x is None:
                continue
            if bevel:
                if x <= 0 or not x.is_integer() or not integral_operand(value, lookup):
                    v.error(_CODE + "bevel", "BEVEL requires a positive integer", value)
            elif rule.kind == "SPACEXY":
                # A directional edge expansion can be zero on either side.
                if x < 0:
                    v.error(_CODE + "distance", "SPACEXY requires nonnegative distances", value)
            elif x <= 0:
                v.error(_CODE + "distance", "Spacing must be positive", value)
        layer = rule.arguments[-1]
        v._validate_value(layer, scope, context="layer")
        kind = selection_layer_kind(v, scope, layer)
        if kind == "error":
            v.error(_CODE + "layer", "Expected a polygon or edge layer", layer)
        elif kind == "edge":
            options = {f.kind: f for f in rule.arguments if isinstance(f, ast.GeometryOption)}
            if "INTERIOR" in options and "EDGE" not in options:
                v.error(_CODE + "interior", "INTERIOR requires a polygon layer or EDGE", options["INTERIOR"])
