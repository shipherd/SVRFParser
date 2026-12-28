"""Structured DFM extension specifications and their named declarations."""

from . import ast, measurement_fields as fields, via_redundancy
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .name_syntax import layer_operand_key
from .scalar_values import constant_number
from .tokens import TokenType as T

HEADS = {("DFM", "SPEC", "EXTEND")}
_COMMAND = "DFM SPEC EXTEND"
_DIRECTIONS = {"HORIZONTAL", "VERTICAL"}
_GAP_LAYERS = {"EXTENDABLE", "EXTEND_REGION", "BLOCKER"}
_COLORS = ("COLOR_A", "COLOR_B")
_KEYS = _DIRECTIONS | _GAP_LAYERS | set(_COLORS) | {
    "GAP", "ONLY", "REFERENCE", "MAXLENGTH", "EXTEND", "BY",
    "SPACE_C2C", "SPACE", "SC_SPACE_C2C", "SC_SPACE", "DC_SPACE_C2C", "DC_SPACE",
}


def _independent_infix(p, i):
    # BY is also an infix operator, but EXTEND BY belongs to a spacing clause.
    return (p._segmenter.starts_infix_line(i)
            and not (p.tokens[i].value == "EXTEND" and fields.head(p, i+1, {"BY"})))


def _key(p):
    i = p._next_non_newline_index()
    if fields.head(p, i, _KEYS) and (i == p.pos or not _independent_infix(p, i)):
        return p.tokens[i].value
    return None


def _take(p, word):
    i = p._next_non_newline_index()
    if _key(p) != word:
        p._field_error(_COMMAND + " requires " + word, i)
    p.pos = i + 1
    return i


def _resume_name(p, keys):
    # A wrapped name can resemble a keyword, but DFM EXTEND and LAYER
    # declarations must not be reinterpreted as a name followed by a field.
    i = p._next_non_newline_index()
    if i != p.pos and not match_tokens(p.tokens, i) and not p._segmenter.starts_operation_at(i):
        fields.resume_before_field(p, 1, keys)


def _name(p):
    _resume_name(p, _DIRECTIONS)
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or i != p.pos and (p._segmenter.starts_infix_line(i) or
                               t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
                               and p._field_starts_statement(i))):
        return None
    if t.type not in {T.IDENT, T.STRING} or not t.value or fields.head(p, i, _DIRECTIONS):
        p._field_error(_COMMAND + " requires a specification name", i)
    if t.type == T.STRING:
        p.pos = i + 1
        name = ast.StringLiteral(t.value)
    else:
        p.pos = i
        name = ast.TraceName(p._parse_name(preserve_case=True))
    return p._finish_node(name, i)


def _layer(p, word):
    i = _take(p, word)
    _resume_name(p, _KEYS)
    j = p._next_non_newline_index()
    if p.tokens[j].type == T.STRING and not p.tokens[j].value:
        p._field_error(word + " requires a layer", j)
    value = fields.argument(p, _KEYS, word, "a layer", layer=True, keep_next=True)
    return p._finish_node(ast.GeometryOption(word, [value]), i)


def _distance(p, word, *, extend=False):
    i = _take(p, word)
    args = [fields.argument(p, _KEYS, word, "a distance", numeric=True, keep_next=True)]
    if extend:
        j = _take(p, "EXTEND")
        _take(p, "BY")
        distance = fields.argument(p, _KEYS, "EXTEND BY", "a distance", numeric=True, keep_next=True)
        args.append(p._finish_node(ast.GeometryOption("EXTEND BY", [distance]), j))
    return p._finish_node(ast.GeometryOption(word, args), i)


def _spacing(p, prefixes):
    args = [_layer(p, "EXTENDABLE"), _layer(p, "REFERENCE")]
    for prefix in prefixes:
        args.append(_distance(p, prefix + "SPACE_C2C"))
        args.append(_distance(p, prefix + "SPACE", extend=True))
    return args


def _regular(p, args):
    # BLOCKER precedes the region in a worked example and follows spacing in the syntax.
    early_blocker = _key(p) == "BLOCKER"
    if early_blocker:
        args.append(_layer(p, "BLOCKER"))
    args.append(_layer(p, "EXTEND_REGION"))
    if _key(p) == "COLOR_A":
        for color in _COLORS:
            i = _take(p, color)
            children = _spacing(p, ("SC_", "DC_"))
            args.append(p._finish_node(ast.GeometryOption(color, children), i))
    else:
        args.extend(_spacing(p, ("",)))
    if not early_blocker and _key(p) == "BLOCKER":
        args.append(_layer(p, "BLOCKER"))
    if _key(p) == "MAXLENGTH":
        args.append(_distance(p, "MAXLENGTH"))


def _gap(p, args):
    i = _take(p, "GAP")
    only = _key(p) == "ONLY"
    if only:
        _take(p, "ONLY")
    args.append(p._finish_node(ast.GeometryOption("GAP ONLY" if only else "GAP", []), i))
    # GAP examples also put both optional layer fields before EXTENDABLE.
    seen = set()
    while (word := _key(p)) in _GAP_LAYERS and word not in seen:
        seen.add(word)
        args.append(_layer(p, word))
    if "EXTENDABLE" not in seen:
        p._field_error("GAP requires EXTENDABLE")
    if not only and "EXTEND_REGION" not in seen:
        p._field_error("GAP requires EXTEND_REGION unless ONLY is specified")


def _recover(p, error):
    # A malformed field can leave more specification rows, not new statements.
    while error.recovery_end is not None and error.recovery_limit is not None:
        fields.recover_field_row(p, error)
        end = error.recovery_end
        i = p._next_non_newline_index(end)
        if i >= error.recovery_limit or _independent_infix(p, i):
            break
        if not fields.head(p, i, _KEYS):
            # Wrapped values are unambiguous next to a field keyword.
            tail = fields.atom_end(p, i)
            if (tail is None or p._field_starts_statement(i) or not (
                    fields.head(p, end-1, _KEYS) or fields.head(p, p._next_non_newline_index(tail), _KEYS))):
                break
        error.recovery_end = i + 1


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    try:
        name = _name(p)
        if name is not None:
            args.append(name)
            direction = _key(p)
            # A name alone declares a specification for forward references.
            if direction in _DIRECTIONS:
                i = _take(p, direction)
                args.append(p._finish_node(ast.GeometryOption(direction, []), i))
                if _key(p) == "GAP":
                    _gap(p, args)
                else:
                    _regular(p, args)
            if _key(p):
                p._field_error("Unexpected option in " + _COMMAND)
            fields.no_extra_field(p, _COMMAND)
    except ParseError as error:
        _recover(p, error)
        raise
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _COMMAND + " requires a specification name", node)
        return
    via_redundancy.record_extend(v, node, scope)
    v._validate_value(node.arguments[1:], scope)
    reference = None
    for option in node.arguments[1:]:
        if option.kind == "MAXLENGTH":
            value, = option.arguments
            length = constant_number(value)
            if length is not None and length <= 0:
                v.error("semantic.dfm_extend.maxlength", "MAXLENGTH must be positive", value)
        elif option.kind in _COLORS:
            layer = next(f.arguments[0] for f in option.arguments if f.kind == "REFERENCE")
            key = layer_operand_key(layer)
            if key is not None and key == reference:
                v.error("semantic.dfm_extend.reference", "Colors require different reference layers", layer)
            reference = key
