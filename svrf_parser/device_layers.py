"""Device seed layers and the LVS directives that consume named layers."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import head, next_field_infix
from .name_syntax import layer_operand_key
from .preprocessor_guards import coverage
from .semantic_original_layers import require_origin, require_original
from .tokens import TokenType as T

OP = "DEVICE LAYER"
ANNOTATE = ("LVS", "ANNOTATE", "DEVICES")
LARGE = ("LVS", "LARGE", "DEVICE", "LAYER")
PUSH = ("LVS", "PUSH", "DEVICES")
HEADS = {ANNOTATE, LARGE, PUSH}
_OPTIONS = {"TEMPLATE", "ANNOTATE", "EXCLUDE", "UNUSED", "PROPERTY"}


def starts_at(tokens, i):
    """A quoted 'LAYER' is a device name, not part of the operation head."""
    return (i + 1 < len(tokens) and tokens[i].type == T.IDENT and tokens[i].value == "DEVICE"
            and tokens[i + 1].type == T.IDENT and tokens[i + 1].value == "LAYER")


def _option(p, i):
    # EXCLUDE CELL starts a directive, not the EXCLUDE UNUSED option.
    return head(p, i, _OPTIONS) and not match_tokens(p.tokens, i)


def _bad_field(p, message, i):
    end = i
    while (p.tokens[end].type not in {T.EOF, T.NEWLINE, T.PREPROCESSOR, T.RULE_COMMENT}
           and p.tokens[end].raw not in {"{", "}"} and not p._field_definition(end)):
        if not _option(p, end) and p._field_starts_statement(end):
            break
        if (p.tokens[end].raw == "(" and p.tokens[end+1].type in {T.IDENT, T.STRING}
                and p.tokens[end+2].raw == ")"):
            end += 2
        elif p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        end += 1
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _finish(p, op):
    i = p.pos
    t = p.tokens[i]
    if not p._field_definition(i) and (
            t.type in {T.NUMBER, T.STRING} or t.raw in {"(", "$", "["}
            or t.type == T.IDENT and t.value not in p._segmenter.config.infix_words
            and not p._field_starts_statement(i) and not p._segmenter.starts_infix_line(i)):
        _bad_field(p, "Unexpected extra value after " + op, i)


def _name_at(p, i, *, selector=False, model=False):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or not t.value or p._field_definition(i):
        return False
    if t.type == T.STRING or p.tokens[i+1].raw in {":", "::"}:
        return True
    if model and p.tokens[p._next_non_newline_index(i+1)].raw == ")":
        return True
    if selector and i == p.pos and not match_tokens(p.tokens, i):
        return True
    return not (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)


def _layer(p, i):
    p.pos = i
    if p.tokens[i].type == T.STRING:
        node = ast.StringLiteral(p._advance().value)
    else:
        node = ast.LayerRef(p._parse_name())
    return p._finish_node(node, i)


def _push_option(p):
    i = p._next_non_newline_index()
    separate = head(p, i, {"SEPARATE"})
    if separate:
        p.pos = i+1
        if not p._take_field_token(T.IDENT, "PROPERTIES"):
            _bad_field(p, "SEPARATE requires PROPERTIES", p._next_non_newline_index())
    j = p._next_non_newline_index()
    if not head(p, j, {"YES", "NO"} if separate else {"YES", "NO", "LDE"}):
        _bad_field(p, "Expected a switch in LVS PUSH DEVICES", j)
    value = p.tokens[j].value
    p.pos = j+1
    if separate:
        value = "SEPARATE PROPERTIES " + value
        # Observed in deployed decks, not listed in the local reference.
        if value.endswith(" YES") and p._take_field_token(T.IDENT, "AGF"):
            value += " AGF"
    elif value == "YES" and p._take_field_token(T.IDENT, "LDE"):
        value = "YES LDE"
    _finish(p, "LVS PUSH DEVICES")
    return p._finish_node(ast.GeometryOption(value, []), i)


def directive(p, words, end):
    start = p._cur()
    p.pos = end
    if tuple(words) == PUSH:
        return ast.Directive(words, [_push_option(p)], **p._loc(start))
    op = " ".join(words)
    args = []
    while _name_at(p, i := p._next_non_newline_index()):
        if next_field_infix(p, i):
            break
        args.append(_layer(p, i))
        if tuple(words) == ANNOTATE:
            break
    if not args:
        _bad_field(p, op + " requires a layer name", i)
    _finish(p, op)
    return ast.Directive(words, args, **p._loc(start))


def _selector(p, i):
    # Keep the existing compact selector interface, including model case and quotes.
    p.pos = i + 1
    spelling = p.tokens[i].raw
    if p._take_field_token(T.SYMBOL, "("):
        j = p._next_non_newline_index()
        if not _name_at(p, j, model=True):
            _bad_field(p, "Expected a model in DEVICE LAYER", j)
        spelling += "(" + p.tokens[j].raw + ")"
        p.pos = j+1
        if not p._take_field_token(T.SYMBOL, ")"):
            _bad_field(p, "Expected ')' after DEVICE LAYER model", p._next_non_newline_index())
    return spelling


def _bracket_error(p, opening, close):
    end = opening+1
    if close is not None:
        end = close+1
        message = "Unexpected option in DEVICE LAYER"
    else:
        while p.tokens[end].type not in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} and p.tokens[end].raw != "}":
            end += 1
        message = "Unclosed DEVICE LAYER annotation program"
    token = p.tokens[opening]
    raise ParseError(message, token.line, token.col, token,
                     recovery_end=end, recovery_limit=p._next_non_newline_index(end))


def _program(p, opening):
    close = p._segmenter.closing_bracket(opening)
    if close is None:
        _bracket_error(p, opening, close)
    p.pos = opening
    try:
        block = p._device_specification(annotation=True)
        if p.pos != close+1:
            p._field_error("Expected ']' after DEVICE LAYER program", p.pos)
        return block
    except ParseError as error:
        error.recovery_end = close+1
        error.recovery_limit = p._next_non_newline_index(close+1)
        raise


def parse(p, loc):
    mods, sites = [], []

    def add(value, first):
        mods.append(value)
        sites.append(p._finish_node(ast.TraceName(value), first) if isinstance(value, str) else value)

    i = p._next_non_newline_index()
    template = head(p, i, {"TEMPLATE"})
    if template:
        p.pos = i+1
        add("TEMPLATE", i)
        i = p._next_non_newline_index()
    if _option(p, i) or not _name_at(p, i, selector=True):
        if template or _option(p, i) or p.tokens[i].type in {T.NUMBER, T.STRING} or p.tokens[i].raw == "(":
            _bad_field(p, "Expected a selector in DEVICE LAYER", i)
        return ast.DRCOp(OP, **loc)
    add(_selector(p, i), i)
    i = p._next_non_newline_index()
    if head(p, i, {"ANNOTATE"}):
        p.pos = i+1
        add("ANNOTATE", i)
        while not head(p, i := p._next_non_newline_index(), _OPTIONS) and _name_at(p, i):
            if i != p.pos and next_field_infix(p, i):
                break
            add(_layer(p, i), i)
        if p.tokens[i].raw == "[":
            add(_program(p, i), i)
            i = p._next_non_newline_index()
    if head(p, i, {"EXCLUDE"}) and _option(p, i):
        p.pos = i+1
        if not p._take_field_token(T.IDENT, "UNUSED"):
            _bad_field(p, "EXCLUDE requires UNUSED", p._next_non_newline_index())
        add("EXCLUDE UNUSED", i)
        i = p._next_non_newline_index()
    if head(p, i, {"PROPERTY"}):
        p.pos = i+1
        add("PROPERTY", i)
        i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        _bracket_error(p, i, p._segmenter.closing_bracket(i))
    if _option(p, i):
        _bad_field(p, "Unexpected option in DEVICE LAYER", i)
    _finish(p, OP)
    node = ast.DRCOp(OP, modifiers=mods, **loc)
    node._modifier_sites = tuple(sites)
    return node


def _wrong_output(definition):
    if definition is None:
        return False  # Macro arguments have no known layer origin here.
    expr = getattr(definition, "expression", None)
    if isinstance(expr, ast.MacroCall):
        return False
    return not (isinstance(expr, ast.DRCOp) and expr.op == OP and "ANNOTATE" in expr.modifiers)


def _wrong_input(definition):
    if definition is None:
        return False
    expr = getattr(definition, "expression", None)
    if isinstance(expr, ast.MacroCall):
        return False
    return not (isinstance(expr, ast.DRCOp) and
                (expr.op == "DFM PROPERTY" or expr.op.startswith("DFM PROPERTY ")))


def validate_directive(v, node, scope):
    if tuple(node.keywords) == PUSH:
        region = v.symbol_table.guards.resolve(scope.branch_path)
        if region is not None:
            v.device_push.setdefault(scope.lexical_owners, []).append((node.arguments[0], region))
        return
    if tuple(node.keywords) == LARGE:
        for layer in node.arguments:
            require_original(v, layer, scope, "semantic.device_layer.original_layer",
                             "LVS LARGE DEVICE LAYER requires an original layer")
            v._validate_value(layer, scope, context="layer")
        return
    layer, = node.arguments
    v._validate_value(layer, scope, context="layer")
    require_origin(v, layer, scope, _wrong_output, "semantic.device_layer.annotation_source",
                   "LVS ANNOTATE DEVICES requires a DEVICE LAYER ANNOTATE result")
    key = layer_operand_key(layer)
    region = v.symbol_table.guards.resolve(scope.branch_path)
    if key and region is not None:
        seen = v.annotated_devices.setdefault((scope.lexical_owners, key), set())
        level = coverage(seen, region)
        if level:
            (v.error if level == 2 else v.warning)("semantic.device_layer.duplicate_annotation",
                                                  "Duplicate LVS ANNOTATE DEVICES layer", layer)
        seen.add(region)


def check_push(v):
    for rows in v.device_push.values():
        disabled = {region for option, region in rows if option.kind == "NO"}
        modes = {False: set(), True: set()}
        for option, region in rows:
            seen = modes[option.kind.startswith("SEPARATE ")]
            previous = coverage(seen, region)
            if previous:
                (v.error if previous == 2 else v.warning)(
                    "semantic.device_layer.duplicate_push", "Repeated form of LVS PUSH DEVICES", option)
            seen.add(region)
            if option.kind.startswith("SEPARATE PROPERTIES YES") and (off := coverage(disabled, region)):
                (v.error if off == 2 else v.warning)(
                    "semantic.device_layer.push_disabled", "Property separation requires device pushdown", option)


def validate_operation(v, node, scope, pending):
    layers = []
    program = None
    for field in node.modifiers:
        if isinstance(field, ast.PropertyBlock):
            program = field
        elif isinstance(field, (ast.LayerRef, ast.StringLiteral)):
            layers.append(field)
            v._validate_value(field, scope, context="layer")
            require_origin(v, field, scope, _wrong_input, "semantic.device_layer.property_source",
                           "ANNOTATE requires a DFM PROPERTY output layer")
    if len(layers) > 1 and (not program or not program.properties):
        v.error("semantic.device_layer.annotation_program",
                "Multiple annotation layers require a device annotation program", layers[1])
    if program is not None:
        pending.append(("node", (program, scope)))
