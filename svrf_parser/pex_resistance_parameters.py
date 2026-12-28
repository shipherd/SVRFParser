"""Layer and via resistance parameters."""

from . import ast, rectangles
from .drc_print import _postfix
from .exceptions import ParseError
from .layout_input_layers import _prefix_operation
from .measurement_fields import argument, atom_end, head, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, ascii_name_key, name_from_span, spelled_name
from .offgrid import layer_type
from .pex_net_selectors import _name_end
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEAD = ("PEX", "RESISTANCE", "PARAMETERS")
HEADS = {HEAD}
_FLAGS = {"ALLANGLE", "SLOTTED"}
_BASE = _FLAGS | {"TC1", "TC2", "MAXLENGTH", "MAXAREA", "MAXRATIO", "BULKRESISTANCE", "BULKMINWIDTH"}
_KEYS = _BASE | {"RSH", "TRIM_VIAS"}
_TRIM = {"YES", "NO", "MERGE"}
_INVALID = "semantic.directive.invalid_value"


def _operation_input(p, i):
    # An option word can itself be a layer. A complete prefix operation,
    # however, needs no input from the end of the parameter list.
    if p.tokens[i].type not in NAME_PART_TYPES and p.tokens[i].raw != "(":
        return False
    op = atom_end(p, i)
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    if _postfix(p, op):
        return True
    word = p.tokens[op].value
    if word == "RECTANGLE":
        return rectangles.postfix(p, op+1)
    seg = p._segmenter
    if word not in seg.config.infix_words and word != "WITH":
        return False
    kind, words, end = seg.expression_head(op)
    if kind == "primary" or not kind and word == "WITH":
        return False
    if words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    if kind in {"selection", "width", "neighbor"} or words == ("NOT", "ANGLE"):
        return p.tokens[p._next_non_newline_index(end)].raw in seg.config.comparison_symbols
    return not _prefix_operation(p, op)


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or _operation_input(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _recovery_end(p, end):
    # Keep wrapped bad fields together, without claiming a following definition.
    while True:
        name = p.tokens[end].type in NAME_PART_TYPES
        tail = _name_end(p, end) if name else end + 1
        if name and p.tokens[tail].raw in {":", "::"}:
            tail += 1
        elif _boundary(p, end):
            return end
        elif p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or tail
        elif head(p, end, {"TRIM_VIAS"}):
            # MERGE is also an operation, but belongs to this malformed clause.
            mode = p._next_non_newline_index(end + 1)
            if head(p, mode, _TRIM) and not _operation_input(p, mode):
                tail = mode + 1
        end = p._next_non_newline_index(tail)


def _issue(p, i, message):
    end = _recovery_end(p, i)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _checked_end(p, i):
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Expected a qualified name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    return end


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i)


def _scalar(p, key):
    i = p._next_non_newline_index()
    name = _checked_end(p, i) if p.tokens[i].type == T.IDENT else i + 1
    # A qualified variable is not a call when a separate grouped input follows.
    if name > i + 1 and p.tokens[name].raw == "(" and p.tokens[name-1].end_offset != p.tokens[name].offset:
        end = name
    else:
        end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value")
    if end == name and end > i + 1:
        return _name(p, i, end)
    # Redundant parentheses can disappear on formatting.
    quoted = False
    for j in range(i + 1, end):
        quoted |= p.tokens[j].type == T.STRING
        if p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}:
            _checked_end(p, j)
            if _reserved(p, j):
                _issue(p, i, key + " requires a numeric value")
    try:
        value = argument(p, _KEYS, key, "a numeric value", numeric=True)
    except ParseError as error:
        # A malformed group still owns the rest of this option list.
        error.recovery_end = error.recovery_limit = _recovery_end(p, p._next_non_newline_index(end))
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, key):
    i = p._next_non_newline_index()
    if not head(p, i, {key}) or _operation_input(p, i):
        _issue(p, i, "Expected " + key)
    p.pos = i + 1
    values = []
    if key == "TRIM_VIAS":
        j = p._next_non_newline_index()
        if not head(p, j, _TRIM) or _operation_input(p, j):
            _issue(p, j, "Expected YES, NO or MERGE after TRIM_VIAS")
        p.pos = j + 1
        values.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
    elif key not in _FLAGS:
        values.append(_scalar(p, key))
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while len(args) < 2 and p.tokens[i].type in {T.IDENT, T.STRING} and not head(p, i, _KEYS):
        end = _checked_end(p, i)
        if _boundary(p, i):
            break
        args.append(_name(p, i, end))
        i = p._next_non_newline_index()

    if not _boundary(p, i):
        if not args:
            _issue(p, i, "Expected a resistance layer")
        if head(p, i, {"RSH", "TRIM_VIAS"}):
            if len(args) != 2:
                _issue(p, i, "Expected two layers for " + p.tokens[i].value)
            keys = ("RSH", "MAXLENGTH", "MAXAREA") if p.tokens[i].value == "RSH" else ("TRIM_VIAS",)
            args.extend(_option(p, key) for key in keys)
        else:
            remaining = _BASE.copy()
            while head(p, i, remaining) and not _operation_input(p, i):
                key = p.tokens[i].value
                args.append(_option(p, key))
                remaining.remove(key)
                i = p._next_non_newline_index()
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field in PEX RESISTANCE PARAMETERS")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            yield "layer", field
        elif field.kind != "TRIM_VIAS" and field.arguments:
            yield "scalar", field.arguments[0]


def _text(layer):
    return layer.name if isinstance(layer, ast.LayerRef) else layer.value


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a resistance layer", node)
        return
    layers = 0
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            layers += 1
            name = _text(field)
            if not name:
                v.error(_INVALID, "Expected a nonempty layer name", field)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)
                if layer_type(v, scope, field) in {"edge", "error", "invalid"}:
                    v.error("semantic.pex.polygon", "Expected a polygon layer", field)
            continue
        key = field.kind
        if key in _FLAGS or key == "TRIM_VIAS":
            continue
        if key == "MAXAREA" and layers != 2 or key == "MAXRATIO" and layers != 1:
            v.error("semantic.directive.argument_shape", "Wrong layer count for " + key, field)
        value, = field.arguments
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error)
        if x is None or key in {"TC1", "TC2"}:
            continue
        if key == "MAXRATIO" and x < 1:
            v.error(_INVALID, "MAXRATIO must be at least 1", value)
        elif x < 0:
            v.error(_INVALID, key + " must be nonnegative", value)


def _sheet_layer(args):
    # RESISTANCE SHEET and RHO retain qualified names as separate positional fields.
    if not args or not isinstance(args[0], str):
        return None
    end = 1
    while (end + 1 < len(args) and type(args[end]) is str and args[end] in {":", "::"}
           and isinstance(args[end+1], (str, int))):
        end += 2
    return ascii_name_key("".join(map(str, args[:end])))


def finish(v, statements):
    sheets, bulk = {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in {("RESISTANCE", "SHEET"), ("RESISTANCE", "RHO")}:
            name = _sheet_layer(args)
            if name:
                sheets.setdefault(name, set()).add(region)
        elif words == HEAD and any(isinstance(a, ast.GeometryOption) and a.kind == "BULKRESISTANCE" for a in args):
            for role, layer in fields(node):
                if role == "layer":
                    bulk.append((layer, region))
    for layer, region in bulk:
        level = coverage(sheets.get(ascii_name_key(_text(layer)), set()), region)
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.pex.bulk_resistance", "BULKRESISTANCE conflicts with a layer resistance model", layer)
