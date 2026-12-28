"""PEX netlist output requests and 3DIC via-model bindings."""

import math

from . import ast, rectangles, text_selection
from .command_dictionary import match_selector_command, match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, no_extra_field, reject_bracket_field
from .rule_groups import closed_string
from .scalar_values import scoped_lookup
from .tokens import TokenType as T

NETLIST = ("PEX", "NETLIST")
STACK = (*NETLIST, "3DIC")
HEADS = {NETLIST, STACK}

_FORMATS = {"HSPICE", "DSPF", "SPEF", "SPECTRE", "ELDO", "CALIBREVIEW", "SPICE"}
_MODES = {"LAYOUTNAMES", "SOURCENAMES", "SCHEMATICONLY", "SOURCEBASED"}
_VARIANTS = {"PRIMETIME", "MPOWER", "TOTEM", "QUICKCAP"}
_MODELS = {"LUMPED", "DISTRIBUTED"}
_LEGACY = {"LAYOUT", "SOURCE", "MASK"}
_SUFFIX = {
    "TOTEM": {"CALIBRATED"}, "LAYERMAP": {"CALIBRATED"}, "LOCATION": {"DBU"},
    "MULTITXTPORT": {"VIRTUALCONNECT"}, "NOINSTANCEX": {"LEADINGX"},
    "RWIDTH": {"MINIMUM", "RMINWIDTH"}, "STRINGQUOTES": {"YES", "NO"},
}
_QUOTED = {"BUSDELIM", "PINDELIM", "PINNAMESEP"}
_PIN_DELIMITERS = {"SPEF": {":", "."}, "CALIBREVIEW": {"_", ":", "."}}
_COMMON = {
    "CLAYER", "CLOCATION", "COORDSCALE", "GROUND", "LOCATION", "MLAYER", "RACTUAL",
    "RLAYER", "RLENGTH", "RLOCATION", "RSCALE", "RSHEET", "RSHEETSI", "RTHICKNESS",
    "RWIDTH", "SEPARATOR", "STRINGQUOTES",
}
_OPTIONS = {
    "HSPICE": _COMMON | {"FLATTENXCELLS", "LISTPROBES", "NOINSTANCEX", "PINNAMESEP", "PRUNE",
                         "RAREA", "RCNAMED", "RVIACOUNT", "SINGLEFILE", "TCOEFF"},
    "DSPF": _COMMON | {"PRIMETIME", "MPOWER", "TOTEM", "BUSDELIM", "FLATTENXCELLS", "LAYERMAP",
                       "MULTITXTPORT", "NETNAME", "NOINSTANCESECTION", "NOINSTANCEX", "NOTOPSUBCKT",
                       "PRUNE", "RAREA", "RCNAMED", "RVIACOUNT", "TCOEFF"},
    "SPEF": _COMMON | {"PRIMETIME", "BUSDELIM", "MAPNAMES", "MULTIVALUES", "NODELOCATION",
                       "NOINSTANCEX", "PINDELIM", "RAREA", "RVIACOUNT"},
    "SPECTRE": _COMMON | {"LISTPROBES", "NOINSTANCEX", "RVIACOUNT", "SINGLEFILE", "TCOEFF"},
    "ELDO": _COMMON | {"LISTPROBES", "PRUNE", "RCNAMED", "RVIACOUNT", "SINGLEFILE", "TCOEFF"},
    "CALIBREVIEW": _COMMON | {"MPOWER", "ICELLMAP", "NOINSTANCEX", "PINDELIM", "TCOEFF"},
    "SPICE": {"QUICKCAP"},
}
_KEYS = _MODES.union(*_OPTIONS.values())
_RESERVED = _FORMATS.union(_KEYS, *_SUFFIX.values())
_STACK_KEYS = {"CELL", "CALIBRATED", "FILE", "CORNER", "SUBNODE", "FLIP"}


def _key(p, i, choices):
    if head(p, i, choices) and p._compact_field_end(i, path=True) == i + 1:
        return p.tokens[i].value
    return None


def _layer_input(p, i, *, value_slot=False, optional_name=False):
    """Does the following operation need this token as its left input?"""
    seg = p._segmenter
    if not seg.starts_infix_line(i):
        return False
    if p.tokens[i].raw == "(":
        return True
    op = atom_end(p, i)
    if (p.tokens[op + 1].raw in {":", "::"} or p._field_definition(op)
            or p._compact_field_end(op, path=True) != op + 1):
        return False
    kind, _, end = seg.expression_head(op)
    if not kind:
        end = op + 1
    word = p.tokens[end - 1].value
    arg = p._next_non_newline_index(end)
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "RECTANGLE":
        return rectangles.postfix(p, end)
    if word == "HOLES" and head(p, arg, {"INNER", "EMPTY", "SINGULAR"}):
        return True
    if word in {"COPY", "DONUT", "HOLES"}:
        return (not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
                or arg > end and p._field_starts_statement(arg))
    if kind in {"selection", "width", "neighbor"} or word == "ANGLE":
        return p.tokens[arg].raw in seg.config.comparison_symbols
    if word == "AND" and p.tokens[arg].raw in seg.config.comparison_symbols:
        return True
    if optional_name and word == "AND" and _key(p, arg, _RESERVED):
        return False
    name_filter = kind in {"net_names", "text"}
    if not name_filter and not next_field_infix(p, i):
        return False
    # Only an open value slot can take a name before a complete prefix
    # operation. Otherwise a multi-input Boolean operation owns all inputs.
    if not name_filter and not value_slot:
        return True
    right = atom_end(p, arg)
    if right is None:
        return True
    if name_filter:
        name = p._next_non_newline_index(right)
        if p.tokens[name].raw == "?":
            return False
        return (p.tokens[name].type not in {T.IDENT, T.STRING, T.NUMBER}
                or p._field_definition(name) or p._field_starts_statement(name)
                or name != right and seg.starts_infix_line(name)
                or kind == "text" and head(p, name, text_selection.HEADS))
    if word == "AND" and p.tokens[right].raw in seg.config.comparison_symbols:
        return False
    return (atom_end(p, right) is None or head(p, right, seg.config.modifier_starters)
            or p._field_definition(right) or p._field_starts_statement(right))


def _missing(p, i, message):
    # A required field must not claim the next command during error recovery.
    if p._field_starts_statement(i) or _layer_input(p, i):
        t = p.tokens[i]
        raise ParseError(message, t.line, t.col, t, recovery_end=p.pos, recovery_limit=i)
    p._field_error(message, i)


def _name(p, keys, label, *, optional=False, quoted=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    # A compact pathname may start with a command or option spelling.
    blocked = (_key(p, i, keys) or (quoted and t.type != T.STRING)
               or _layer_input(p, i, value_slot=True, optional_name=optional)
               or (t.type == T.IDENT and p._compact_field_end(i, path=True) == i + 1
                   and p._field_starts_statement(i)))
    value = None if blocked else p._literal_field(path=True)
    if value is None:
        if optional:
            return None
        _missing(p, i, label + (" requires a quoted value" if quoted else " requires a name"))
    if t.type == T.STRING and not closed_string(t.raw):
        raise ParseError("Unterminated quoted netlist value", t.line, t.col, t,
                         recovery_end=p.pos, recovery_limit=p.pos)
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def _scale(p, label, reserved, *, optional=False):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    j = p._next_non_newline_index(i + 1) if t.raw in {"+", "-"} else i
    if p.tokens[j].type == T.NUMBER and not p._field_definition(j) and not _layer_input(p, i, value_slot=True):
        x = p.tokens[j].value
        p.pos = j + 1
        return p._finish_node(ast.NumberLiteral(-x if t.raw == "-" else x), i)
    if (t.type == T.IDENT and p._compact_field_end(i, path=True) == i + 1
            and not _key(p, i, reserved) and not p._field_starts_statement(i)):
        return _name(p, reserved, label, optional=optional)
    if not optional:
        _missing(p, i, label + " requires a number or variable")
    return None


def _legacy_command(p, i, key, named):
    # Only an open naming slot can take LAYOUT before TEXT LAYER, TEXT DEPTH, etc.
    if key != "MASK":
        return (match_tokens if named else match_selector_command)(p.tokens, i) is not None
    # MASK Svdb can precede a definition or qualified operand named DIRECTORY.
    hit = match_tokens(p.tokens, i)
    if not hit:
        return False
    end = hit[1]
    return not p._field_definition(end - 1) and p.tokens[p._next_non_newline_index(end)].raw not in {":", "::"}


def _output(p, command):
    i = p._next_non_newline_index()
    if p.tokens[i].type == T.EOF:
        return []  # Preserve the missing-argument diagnostic on a bare command.
    args = []
    model = _key(p, i, _MODELS)
    if model:
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(model, []), i))
    reserved = _RESERVED | _LEGACY if model else _RESERVED
    args.append(_name(p, _FORMATS, command))
    start = p._next_non_newline_index()
    fmt = _key(p, start, _FORMATS)
    if not fmt:
        _missing(p, start, "Expected a netlist format")
    p.pos = start + 1
    scale = _scale(p, fmt, reserved, optional=True)
    args.append(p._finish_node(ast.GeometryOption(fmt, [scale] if scale else []), start))
    named = False
    while True:
        i = p._next_non_newline_index()
        if named and _layer_input(p, i):
            break
        key = _key(p, i, _KEYS)
        if not key:
            if not model or not (key := _key(p, i, _LEGACY)) or _legacy_command(p, i, key, named):
                break
        if key in _MODES or key in {"LAYOUT", "SOURCE"}:
            named = True
        p.pos = i + 1
        fields = []
        if key in {"SOURCENAMES", "SCHEMATICONLY", "MASK"}:
            name = _name(p, reserved, key, optional=True)
            if name is not None:
                fields.append(name)
        elif key in _QUOTED or key in {"GROUND", "SEPARATOR"}:
            fields.append(_name(p, reserved, key, quoted=key in _QUOTED))
        elif key in {"RSCALE", "COORDSCALE"}:
            fields.append(_scale(p, key, reserved))
        elif key in _SUFFIX:
            j = p._next_non_newline_index()
            suffix = _key(p, j, _SUFFIX[key])
            if suffix and (key == "STRINGQUOTES" or not _layer_input(p, j)):
                p.pos = j + 1
                key += " " + suffix
            elif key == "STRINGQUOTES":
                _missing(p, j, "STRINGQUOTES requires YES or NO")
        args.append(p._finish_node(ast.GeometryOption(key, fields), i))
    return args


def _stack(p, command):
    args = []
    i = p._next_non_newline_index()
    selector = _key(p, i, {"CELL", "CALIBRATED"})
    if selector:
        p.pos = i + 1
        name = _name(p, _STACK_KEYS, selector)
        args.append(p._finish_node(ast.GeometryOption(selector, [name]), i))
    else:
        args.append(_name(p, _STACK_KEYS, command))
    for key in ("FILE", "CORNER", "SUBNODE", "FLIP"):
        i = p._next_non_newline_index()
        if not _key(p, i, {key}) or (key != "FILE" and _layer_input(p, i)):
            if key == "FILE":
                _missing(p, i, "PEX NETLIST 3DIC requires FILE")
            continue
        p.pos = i + 1
        fields = [] if key == "FLIP" else [_name(p, _STACK_KEYS, key)]
        args.append(p._finish_node(ast.GeometryOption(key, fields), i))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = " ".join(words)
    stack = tuple(words) == STACK
    args = _stack(p, command) if stack else _output(p, command)
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[":
        p.pos = i
        reject_bracket_field(p, command)
    # A following infix operation can start with an option spelling or a literal.
    if not _layer_input(p, i):
        if (_key(p, i, _STACK_KEYS if stack else _RESERVED)
                or p.tokens[i].raw in {",", "<", "<=", "==", "!=", ">=", ">"}):
            p._field_error("Unexpected option in " + command, i)
        t = p.tokens[i]
        if t.type in {T.STRING, T.NUMBER} and not p._field_definition(i):
            raise ParseError("Unexpected extra value after " + command, t.line, t.col, t,
                             recovery_end=i + 1, recovery_limit=i + 1)
        no_extra_field(p, command)
    return ast.Directive(words, args, **p._loc(start))


def _finite(value):
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def format_scale(node):
    args = node.arguments
    if tuple(node.keywords) != NETLIST or not args:
        return None
    index = 2 if isinstance(args[0], ast.GeometryOption) else 1
    if index < len(args) and isinstance(args[index], ast.GeometryOption) and args[index].arguments:
        return args[index].arguments[0]
    return None


def validate(v, node, scope):
    args = node.arguments
    stack = tuple(node.keywords) == STACK
    if not args:
        v.error("semantic.directive.missing_argument", "Expected a netlist request", node)
        return
    model = isinstance(args[0], ast.GeometryOption) and args[0].kind in _MODELS
    invalid = "semantic.directive.invalid_value"
    shape = "semantic.directive.argument_shape"
    for arg in args:
        for value in arg.arguments if isinstance(arg, ast.GeometryOption) else (arg,):
            if isinstance(value, ast.StringLiteral) and not value.value:
                v.error(invalid, "Expected a nonempty name", value)
    if stack:
        return
    if model:
        args = args[1:]
    modes = _MODES | {"LAYOUT", "SOURCE"} if model else _MODES
    fmt = args[1].kind
    scale = format_scale(node)
    if scale is not None:
        if fmt == "SPEF":
            v.error(shape, "SPEF does not take a scale", scale)
        else:
            value = (scale.value if isinstance(scale, ast.NumberLiteral)
                     else scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)(scale))
            if value is not None and (not _finite(value) or value <= 0):
                v.error(invalid, "Expected a positive netlist scale", scale)
    seen = set()
    mode = variant = None
    first_option = None
    for opt in args[2:]:
        key = opt.kind.split()[0]
        if key in seen or (key in modes and mode) or (key in _VARIANTS and variant):
            v.error(shape, "Repeated or conflicting netlist option", opt)
            continue
        seen.add(key)
        if key in modes:
            mode = key
            if first_option:
                v.error(shape, "Expected naming choice before netlist options", opt)
        elif key in _VARIANTS:
            variant = key
        elif first_option is None:
            first_option = opt
        if ((key not in modes and key not in _OPTIONS[fmt] and not (model and key == "MASK"))
                or opt.kind == "LOCATION DBU" and fmt != "DSPF"
                or opt.kind == "NOINSTANCEX LEADINGX" and fmt not in {"DSPF", "CALIBREVIEW"}):
            v.error(invalid, "Unsupported option for " + fmt, opt)
            continue
        if key in {"PINDELIM", "PINNAMESEP"}:
            value, = opt.arguments
            if value.value and (len(value.value) != 1 or key == "PINDELIM" and value.value not in _PIN_DELIMITERS[fmt]):
                v.error(invalid, "Invalid pin separator for " + fmt, value)
        if key in {"RSCALE", "COORDSCALE"}:
            value, = opt.arguments
            if isinstance(value, ast.NumberLiteral) and not _finite(value.value):
                v.error(invalid, "Expected a finite scale", value)
        if key == "LOCATION" and mode in {"SCHEMATICONLY", "SOURCEBASED"}:
            v.error(shape, "LOCATION conflicts with the naming choice", opt)
        if (key in {mode, variant} and variant == "MPOWER" and "MPOWER" in _OPTIONS[fmt]
                and mode in {"LAYOUTNAMES", "SOURCEBASED"}):
            v.warning(shape, "MPOWER is disabled by the naming choice", opt)
        if key in {"TOTEM", "LAYERMAP"} and {"TOTEM", "LAYERMAP"} <= seen:
            v.warning(shape, "TOTEM conflicts with LAYERMAP", opt)
        if ((opt.kind == "LOCATION DBU" and "COORDSCALE" in seen)
                or (key == "COORDSCALE" and "LOCATION DBU" in seen)):
            v.error(shape, "LOCATION DBU conflicts with COORDSCALE", opt)
        seen.add(opt.kind)
        if key in {"RACTUAL", "RWIDTH"} and "RACTUAL" in seen and seen & {"RWIDTH MINIMUM", "RWIDTH RMINWIDTH"}:
            v.warning(shape, "RACTUAL overrides the RWIDTH qualifier", opt)
    if not mode:
        v.error(shape, "Expected a netlist naming choice", first_option or args[1])
