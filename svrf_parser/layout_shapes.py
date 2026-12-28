"""Free-standing text, layout polygons and clone markers."""

from . import ast
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .numeric_expression import integral_literal
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .semantic_original_layers import validate_original_operand
from .substitute_polygon import invalid_ring
from .tokens import TokenType as T


CLONE_LAYER = ("LAYOUT", "CLONE", "BY", "LAYER")
CLONE_POLYGON = ("LAYOUT", "CLONE", "BY", "POLYGON")
POLYGON = ("POLYGON",)
TEXT = ("TEXT",)
LAYOUT_POLYGON = ("LAYOUT", "POLYGON")
LAYOUT_TEXT = ("LAYOUT", "TEXT")
HEADS = {CLONE_LAYER, CLONE_POLYGON, POLYGON, TEXT, LAYOUT_POLYGON, LAYOUT_TEXT}
_CLONE = "semantic.layout_clone."
_SHAPE = "semantic.layout_shape."
_MORE, _FINAL, _OPTIONAL, _COMPLETE = range(4)


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        end += 2
    return end


def _boundary(p, i, position=_MORE):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    # A comparison or BY needs the preceding input. WITH TEXT can also be
    # a prefix after an optional type, cell or additional clone layer.
    if position != _MORE and (t.type in NAME_PART_TYPES or t.raw == "("):
        op = atom_end(p, i)
        if op is not None and (_postfix(p, op) or position == _COMPLETE and head(p, op, {"WITH"})
                               and head(p, p._next_non_newline_index(op+1), {"TEXT"})):
            return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    # Do not qualify the following assignment with a dangling separator.
    if p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    if (p._field_definition(i) or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i)):
        return True
    # A prefix operation with its own inputs does not take the required layer or set.
    return next_field_infix(p, i) and not (position == _FINAL and _prefix_operation(p, atom_end(p, i)))


def _field_boundary(p, i, kind, n, layer=0):
    if kind in (POLYGON, CLONE_POLYGON):
        position = _MORE if n < 4 else _COMPLETE if n % 2 else _FINAL
    elif n <= layer:
        position = _FINAL if n == layer else _MORE
    # After the optional type, a bare number cannot be a cell name.
    elif (kind == TEXT or p.tokens[i].raw == "("
          or kind != CLONE_LAYER and n > layer + 1 and p.tokens[i].type == T.NUMBER):
        position = _COMPLETE
    else:
        position = _OPTIONAL
    return _boundary(p, i, position)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, _COMPLETE):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end + 1) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _field(p, i, layers):
    # A sign starts a new field, not a difference between adjacent coordinates.
    t = p.tokens[i]
    if t.type == T.NUMBER or t.raw in {"+", "-"}:
        j = i if t.type == T.NUMBER else p._next_non_newline_index(i+1)
        if p.tokens[j].type != T.NUMBER or j != i and _boundary(p, j, _FINAL):
            _issue(p, i, "Expected a signed number")
        p.pos = j + 1
        value = p.tokens[j].value
        return p._finish_node(ast.NumberLiteral(-value if t.raw == "-" else value), i)
    if t.type != T.IDENT and not (layers and t.type == T.STRING):
        _issue(p, i, "Expected an original layer" if layers else "Expected a coordinate or clone set")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated quoted name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _label(p, i):
    t = p.tokens[i]
    if t.type == T.STRING:
        if not closed_string(t.raw):
            _issue(p, i, "Unterminated name")
        p.pos = i + 1
        return p._finish_node(ast.StringLiteral(t.value), i)
    if t.type not in {T.IDENT, T.NUMBER} and t.raw not in {"*", "$", "?"}:
        _issue(p, i, "Expected a text or cell name")
    p.pos = p._compact_field_end(i)
    if p.tokens[p.pos-1].raw in {":", "::"}:
        _issue(p, p.pos-1, "Incomplete name")
    return p._finish_node(ast.TraceName("".join(k.raw for k in p.tokens[i:p.pos])), i)


def _label_before_coordinates(p, i):
    # A command prefix such as LABEL can be a label, but LABEL ORDER is a new statement.
    if p.tokens[i].type != T.IDENT or p.tokens[i].value == "POLYGON" or p._field_definition(i):
        return False
    j = p._next_non_newline_index(i+1)
    for _ in range(2):
        if p.tokens[j].raw in {"+", "-"}:
            j = p._next_non_newline_index(j+1)
        if p.tokens[j].type != T.NUMBER:
            return False
        j = p._next_non_newline_index(j+1)
    return p.tokens[j].type in NAME_PART_TYPES and not _boundary(p, j)


def _shape(p, kind, i):
    args = []
    text = kind in (TEXT, LAYOUT_TEXT)
    if kind == LAYOUT_POLYGON:
        if _boundary(p, i) or p.tokens[i].type != T.NUMBER:
            _issue(p, i, "Expected a polygon vertex count")
        count = _field(p, i, False)
        if not isinstance(count.value, int) or not 2 <= count.value <= len(p.tokens):
            _issue(p, i, "Expected an integer vertex count of at least two")
        args.append(count)
        layer_index = 1 + 2 * count.value
        i = p._next_non_newline_index()
    else:
        layer_index = 3
    first = i
    while not _field_boundary(p, i, kind, len(args), layer_index) or (
            text and not args and _label_before_coordinates(p, i)):
        n = len(args)
        if kind == POLYGON:
            if args and isinstance(args[-1], ast.StringLiteral):
                _issue(p, i, "Expected a coordinate before the polygon layer")
            field = _field(p, i, True)
        elif text and n == 0 and (kind == LAYOUT_TEXT or p.tokens[i].type != T.NUMBER
                                 and p.tokens[i].raw not in {"+", "-"}):
            field = _label(p, i)
        elif n <= layer_index:
            field = _field(p, i, n == layer_index)
        elif kind == TEXT or n > layer_index+2 or (n == layer_index+2 and not isinstance(args[-1], ast.NumberLiteral)):
            _issue(p, i, "Unexpected field after layout object")
        elif n == layer_index+1 and (p.tokens[i].type == T.NUMBER or p.tokens[i].raw in {"+", "-"}):
            field = _field(p, i, False)
        else:
            if p.tokens[i].type == T.NUMBER or p.tokens[i].raw in {"+", "-"}:
                _issue(p, i, "Quote a numeric cell name")
            field = _label(p, i)
        args.append(field)
        i = p._next_non_newline_index()
    if kind == TEXT and len(args) == 2:
        # Without a layer the two fields are erase coordinates, not a label.
        if isinstance(args[0], (ast.TraceName, ast.StringLiteral)):
            stop = p.pos
            args[0] = _field(p, first, False)
            if p.tokens[p._next_non_newline_index()].offset != args[1].start_offset:
                _issue(p, first, "Expected a numeric coordinate")
            p.pos = stop
    elif kind != POLYGON and len(args) <= layer_index:
        _issue(p, i, "Expected coordinate pairs and an original layer")
    elif kind == TEXT and isinstance(args[0], ast.NumberLiteral):
        if p.tokens[first].type != T.NUMBER:
            _issue(p, first, "Quote a signed numeric label")
        args[0] = p._finish_node(ast.TraceName(p.tokens[first].raw), first, first+1)
    return args


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    kind = tuple(words)
    if kind not in (CLONE_LAYER, CLONE_POLYGON):
        args = _shape(p, kind, p._next_non_newline_index())
        return ast.Directive(words, args, **p._loc(start))
    layers = kind == CLONE_LAYER
    args = []
    i = p._next_non_newline_index()
    while not _field_boundary(p, i, kind, len(args)):
        last = i
        args.append(_field(p, i, layers))
        i = p._next_non_newline_index()
    if layers:
        if not args:
            _issue(p, i, "LAYOUT CLONE BY LAYER requires an original layer")
    else:
        if len(args) < 5 or len(args) % 2 == 0:
            _issue(p, i, "Expected at least two coordinate pairs followed by a clone set")
        if not isinstance(args[-1], ast.NumberLiteral):
            _issue(p, last, "Expected a constant clone set number")
    return ast.Directive(words, args, **p._loc(start))


def _bounds(kind, args):
    if kind == TEXT and len(args) == 2:
        return 0, 2
    if kind in (TEXT, LAYOUT_TEXT):
        return 1, 3
    if kind == LAYOUT_POLYGON:
        return 1, 1 + 2 * args[0].value
    return 0, len(args)-1


def fields(node):
    kind = tuple(node.keywords)
    start, end = _bounds(kind, node.arguments)
    for i, field in enumerate(node.arguments):
        if kind == CLONE_LAYER or i == end and kind != CLONE_POLYGON:
            yield "layer", field
        else:
            yield ("scalar" if start <= i < end else "literal"), field


def _validate_field(v, scope, kind, field, context):
    if kind == POLYGON and isinstance(field, ast.LayerRef):
        # POLYGON has no option words. Even a keyword must resolve as a name.
        v._warn_unknown_reference("semantic.reference.undefined", field.name, field, scope,
                                  context=context, quoted=True)
    else:
        v._validate_value(field, scope, context=context)


def validate(v, node, scope):
    args = node.arguments
    kind = tuple(node.keywords)
    clone = kind in (CLONE_LAYER, CLONE_POLYGON)
    prefix = _CLONE if clone else _SHAPE
    if kind == POLYGON and (len(args) < 5 or len(args) % 2 == 0):
        v.error("semantic.directive.polygon_coordinates", "Expected coordinate pairs followed by a layer", node)
        return
    start, end = _bounds(kind, args)
    if kind == CLONE_POLYGON:
        clone_set = constant_number(args[-1])
        if clone_set is None or clone_set < 0 or not clone_set.is_integer() or not integral_literal(args[-1]):
            v.error(_CLONE+"set", "Expected a nonnegative integer clone set", args[-1])
    else:
        for layer in args if kind == CLONE_LAYER else args[end:end+1]:
            if isinstance(layer, ast.StringLiteral) and not layer.value:
                v.error(prefix+"layer_name", "Expected a nonempty original layer name", layer)
            validate_original_operand(v, layer, scope, " ".join(node.keywords), prefix)
            _validate_field(v, scope, kind, layer, "layer")
        if kind == CLONE_LAYER:
            return
    if kind in (TEXT, LAYOUT_TEXT) and start:
        label = args[0].value if isinstance(args[0], ast.StringLiteral) else args[0].name
        if not label or kind == LAYOUT_TEXT and (len(label) > 16383 or "\n" in label or "\r" in label):
            v.error(prefix+"label", "Invalid text label", args[0])
    for field in args[end+1:]:
        if isinstance(field, ast.NumberLiteral):
            value = constant_number(field)
            if (value is None or not value.is_integer() or not integral_literal(field)
                    or kind == LAYOUT_TEXT and value < 0):
                v.error(prefix+"type", "Invalid text type or polygon datatype", field)
        elif isinstance(field, ast.StringLiteral) and not field.value:
            v.error(prefix+"cell", "Expected a nonempty cell name", field)

    guards = v.symbol_table.guards
    numeric = scoped_lookup(v.scalar_values, scope, guards)
    nonscalar = scoped_lookup(v.depth_shapes, scope, guards)
    coords = []
    for field in args[start:end]:
        _validate_field(v, scope, kind, field, "scalar")
        value = constant_number(field, lookup=numeric)
        if value is None and (isinstance(field, ast.NumberLiteral) or nonscalar(field)
                              or scope.knows_layer_like(field.name) and not scope.knows_variable(field.name)):
            v.error(prefix+"coordinate", "Expected a numeric coordinate", field)
        coords.append(value)
    if len(coords) == 2:
        return
    if len(coords) == 4:
        for i in (2, 3):
            if coords[i] is not None and coords[i-2] is not None and coords[i] <= coords[i-2]:
                code = _CLONE+"rectangle" if clone else "semantic.directive.polygon_rectangle"
                v.error(code, "Expected the upper-right corner after the lower-left corner", args[start+i])
                break
    elif invalid_ring(coords):
        v.error(prefix+"polygon", "Coordinates must form a simple polygon", args[start])
