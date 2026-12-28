"""Input text, port and DRC text mapping layers and hierarchy depths."""

from . import ast, directive_scalars, layer_fields, layout_input_layers, rectangles
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .numeric_expression import integral_operand
from .pex_net_selectors import _boundary, _name_end
from .scalar_values import constant_number, scoped_lookup
from .semantic_original_layers import validate_original_operand
from .symbol_availability import Availability
from .tokens import TokenType as T

MAP_LAYER = ("DRC", "MAP", "TEXT", "LAYER")
LAYERS = {("TEXT", "LAYER"), ("PORT", "LAYER", "TEXT"), ("PORT", "LAYER", "POLYGON"),
          ("PORT", "LAYER", "MERGED", "POLYGON"), MAP_LAYER}
DEPTHS = {("TEXT", "DEPTH"), ("PORT", "DEPTH"), ("DRC", "MAP", "TEXT", "DEPTH"),
          ("LVS", "BLACK", "BOX", "PORT", "DEPTH")}
HEADS = LAYERS | DEPTHS
_DEPTH_FLAGS = {"PRIMARY", "ALL"}
_IGNORE = {"IGNORE"}
_EXPECTED = "Expected PRIMARY, ALL or a depth"


def _operator_word(p, i):
    return head(p, i, p._segmenter.config.expression_operator_words) or head(p, i, {"BY", "MASK"})


def _depth_boundary(p, i):
    # A complete prefix operation after a group has both its own inputs.
    if p.tokens[i].raw == "(":
        return directive_scalars.boundary(p, i, field=True)
    if p.tokens[i].raw == "$" and p.tokens[i].end_offset != p.tokens[i+1].offset:
        return _boundary(p, i+1)
    return layer_fields.boundary(p, i)


def _reserved(p, i):
    return _depth_boundary(p, i) or head(p, i, _DEPTH_FLAGS) or _operator_word(p, i)


def _depth_value(p, i, op):
    name_end = _name_end(p, i) if p.tokens[i].type in {T.IDENT, T.STRING} else None
    if name_end is not None and p.tokens[name_end].raw in {":", "::"}:
        layer_fields.issue(p, name_end, "Incomplete qualified name")
    end = scalar_end(p, i, _reserved)
    # Check operator-led continuations before the expression parser claims a command as the RHS.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        j = p._next_non_newline_index(end)
        if p.tokens[j].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(j+1), _reserved)
    if end is not None and end == name_end and end > i+1:
        return layer_fields.operand(p, i)
    if end is None or p.tokens[i].type == T.STRING:
        layer_fields.issue(p, i, _EXPECTED)
    p.pos = i
    try:
        value = argument(p, _DEPTH_FLAGS, op, "PRIMARY, ALL or a depth", numeric=True)
    except ParseError as error:
        # A malformed group must not absorb the next same-line statement.
        error.recovery_end = error.recovery_limit = end
        raise
    if any(p.tokens[j].type == T.STRING for j in range(i+1, end)):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _depth(p, words, op):
    i = p._next_non_newline_index()
    if _depth_boundary(p, i):
        layer_fields.issue(p, i, _EXPECTED)
    if head(p, i, _DEPTH_FLAGS):
        # Preserve the existing TEXT DEPTH PRIMARY keyword layout.
        words = [*words, p.tokens[i].value]
        p.pos = i + 1
        args = []
    else:
        args = [_depth_value(p, i, op)]
    i = p._next_non_newline_index()
    if not _boundary(p, i) and not _list_boundary(p, i, allow_postfix=True):
        layer_fields.issue(p, i, "Unexpected field after hierarchy depth")
    return words, args


def _list_boundary(p, i, allow_postfix):
    stop = layer_fields.boundary(p, i)
    if not allow_postfix:
        return stop
    op = atom_end(p, i)
    if op is None:
        return stop
    if not stop:
        return (layout_input_layers._postfix(p, op)
                or head(p, op, {"RECTANGLE"}) and rectangles.postfix(p, op+1))
    # AND layer > n and NOT AREA layer > n already have their own input.
    if not head(p, op, {"AND", "NOT"}) or op == i+1 and p._field_starts_statement(i):
        return True
    j = p._next_non_newline_index(op+1)
    if p.tokens[op].value == "NOT":
        if not head(p, j, p._segmenter.config.measurement_ops):
            return True
        j = p._next_non_newline_index(j+1)
    end = atom_end(p, j)
    return end is None or p.tokens[end].raw not in p._segmenter.config.comparison_symbols


def _layer_list(p, keys, *, polygon=False):
    args = []
    while not _list_boundary(p, i := p._next_non_newline_index(), polygon):
        if head(p, i, keys):
            return args, i
        t = p.tokens[i]
        if t.type in {T.IDENT, T.STRING} and p.tokens[i+1].raw in {":", "::"}:
            args.append(layer_fields.operand(p, i))
            continue
        sign = t.raw in {"+", "-"}
        if (_operator_word(p, i) or sign and layer_fields.boundary(p, p._next_non_newline_index(i+1))
                or t.type not in NAME_PART_TYPES and t.raw not in {"(", "$", "+", "-"}):
            layer_fields.issue(p, i, "Expected an original layer")
        p.pos = i
        args.append(p._parse_expression(50, context="scalar" if sign else "layer"))
    return args, None


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    op = " ".join(words)
    if tuple(words) in DEPTHS:
        words, args = _depth(p, words, op)
    else:
        keys = _IGNORE if tuple(words) == MAP_LAYER else ()
        args, i = _layer_list(p, keys, polygon=words[-1] == "POLYGON")
        if i is not None:
            p.pos = i + 1
            ignored, j = _layer_list(p, keys)
            if j is not None:
                layer_fields.issue(p, j, "Repeated IGNORE in " + op)
            if not ignored:
                layer_fields.issue(p, p._next_non_newline_index(), op + " IGNORE requires an original layer")
            args.append(p._finish_node(ast.GeometryOption("IGNORE", ignored), i))
        elif not args:
            # The list has already found the next statement, including its left operand.
            i = p._next_non_newline_index()
            t = p.tokens[i]
            raise ParseError(op + " requires an original layer", t.line, t.col, t,
                             recovery_end=i, recovery_limit=i)
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def layers(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            yield from arg.arguments
        else:
            yield arg


def _validate_depth(v, value, scope):
    v._validate_value(value, scope, context="scalar")
    guards = v.symbol_table.guards
    numeric = scoped_lookup(v.scalar_values, scope, guards)
    nonscalar = scoped_lookup(v.depth_shapes, scope, guards)

    def lookup(ref):
        x = numeric(ref)
        if x is None and (nonscalar(ref) or scope.knows_layer_like(ref.name) and not scope.knows_variable(ref.name)):
            v.error("semantic.text_depth.type", "Expected a numeric depth variable", ref)
        return x

    n = constant_number(value, lookup=lookup, on_error=v.error)
    if not integral_operand(value, numeric) or n is not None and (n < 0 or not n.is_integer()):
        v.error("semantic.text_depth.range", "Expected a non-negative integer hierarchy depth", value)


def validate(v, node, scope):
    if tuple(node.keywords) in DEPTHS:
        _validate_depth(v, node.arguments[0], scope)
        return
    op = " ".join(node.keywords)
    for layer in layers(node):
        if isinstance(layer, ast.StringLiteral) and not layer.value:
            v.error("semantic.text_layer.name", "Expected a nonempty layer name", layer)
            continue
        if (isinstance(layer, ast.LayerRef) and scope.knows_variable(layer.name)
                and scope.availability(("layers",), layer.name) in {Availability.ABSENT, Availability.UNAVAILABLE}):
            v.error("semantic.text_layer.original_layer", op + " requires an original input layer", layer)
            continue
        validate_original_operand(v, layer, scope, op, "semantic.text_layer.")
        v._validate_value(layer, scope, context="layer")
