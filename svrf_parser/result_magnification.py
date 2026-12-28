"""Fields of global and per-rule DRC results output controls."""

from . import ast
from .measurement_fields import argument, head, no_extra_field
from .numeric_expression import integral_operand
from .results_database import FORMATS as _FORMATS, compact_path as _compact_path
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

GLOBAL = ("DRC", "MAGNIFY", "RESULTS")
MAP = ("DRC", "CHECK", "MAP")
HEADS = {GLOBAL, MAP}
_AXES = {"X", "Y", "PLACE"}
_LABELS = {"TEXTTAG", "PREFIX", "APPEND", "LAYERNAME"}
_MAP_KEYS = _FORMATS | _LABELS | {"MAXIMUM", "USER", "PSEUDO", "TOP", "COMBINE", "PROPERTIES", "PREC",
                                  "INDEX", "MAG", "MAGX", "MAGY", "AREF", "AUTOREF", "SUBSTITUTE"}
_MODES = {"USER", "USER MERGED", "PSEUDO", "PSEUDO SNAPREDUCE", "TOP", "COMBINE"}


def _number(p, keys, op, label, optional=False, bp=35):
    return argument(p, keys, op, label, numeric=True, keep_next=True, optional=optional, bp=bp)


def _map(p, op):
    args = [p._located_literal_field(path=False, required="Expected a rule or group name")]
    i = p._next_non_newline_index()
    fmt = p.tokens[i].value if head(p, i, _FORMATS) and not _compact_path(p, i) else None
    if fmt:
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(fmt, []), i))
    if fmt != "ASCII":
        for _ in range(2):
            j = p._next_non_newline_index()
            if _compact_path(p, j) or p.tokens[j].type != T.NUMBER and p.tokens[j].raw not in {"(", "+", "-"}:
                break
            args.append(_number(p, _MAP_KEYS, op, "a layer number or datatype"))
    j = p._next_non_newline_index()
    if _compact_path(p, j) or not head(p, j, _MAP_KEYS) and not p._field_starts_statement(j) and not p._segmenter.starts_infix_line(j):
        filename = p._located_literal_field(path=True)
        if filename is not None:
            args.append(filename)
    while head(p, i := p._next_non_newline_index(), _MAP_KEYS):
        key = p.tokens[i].value
        p.pos = i + 1
        values = []
        if key in _LABELS:
            values.append(p._located_literal_field(path=False, required=key + " requires a name"))
        elif key == "MAXIMUM":
            j = p._next_non_newline_index()
            if not head(p, j, {"RESULTS", "VERTICES", "PITCH"}):
                p._field_error("MAXIMUM requires RESULTS, VERTICES or PITCH", j)
            key += " " + p.tokens[j].value
            p.pos = j + 1
            if key != "MAXIMUM PITCH" and p._take_field_token(T.IDENT, "ALL"):
                key += " ALL"
            else:
                values.append(_number(p, _MAP_KEYS, op, "a maximum"))
        elif key in {"MAG", "MAGX", "MAGY", "PREC"}:
            values.append(_number(p, _MAP_KEYS, op, "a positive factor"))
        elif key == "AREF":
            values.append(p._located_literal_field(path=False, required="AREF requires a cell name"))
            for label in ("an array width", "an array length"):
                values.append(_number(p, _MAP_KEYS, op, label))
            value = _number(p, _MAP_KEYS, op, "a minimum element count", optional=True)
            if value is not None:
                values.append(value)
        elif key == "AUTOREF":
            j = p._next_non_newline_index()
            if not head(p, j, _MAP_KEYS) and not p._field_starts_statement(j) and not p._segmenter.starts_infix_line(j):
                prefix = p._located_literal_field(path=False)
                if prefix is not None:
                    values.append(prefix)
        elif key == "SUBSTITUTE":
            while (value := _number(p, _MAP_KEYS, op, "a coordinate", optional=True, bp=50)) is not None:
                values.append(value)
            if len(values) < 4 or len(values) % 2:
                p._field_error("SUBSTITUTE requires at least two coordinate pairs", i)
        elif key in {"USER", "PSEUDO", "INDEX"}:
            suffix = {"USER": "MERGED", "PSEUDO": "SNAPREDUCE", "INDEX": "NOVIEW"}[key]
            if p._take_field_token(T.IDENT, suffix):
                key += " " + suffix
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
    return args


def magnification_arguments(p, op, *, allow_auto=False):
    keys = _AXES | {"AUTO"} if allow_auto else _AXES
    args = []
    if not head(p, p._next_non_newline_index(), keys - {"PLACE"}):
        args.append(_number(p, keys, op, "a magnification"))
    while head(p, i := p._next_non_newline_index(), keys):
        key = p.tokens[i].value
        p.pos = i + 1
        values = [_number(p, keys, op, "a magnification")] if key in {"X", "Y"} else []
        args.append(p._finish_node(ast.GeometryOption(key, values), i))
    return args


def parse(p, words, end):
    start = p._cur()
    op = " ".join(words)
    p.pos = end
    if tuple(words) == MAP:
        args = _map(p, op)
    else:
        args = magnification_arguments(p, op)
    no_extra_field(p, op)
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def fields(node):
    """Each scalar with its own domain; never look for keywords in literal slots."""
    for field in node.arguments:
        if isinstance(field, ast.GeometryOption):
            for i, x in enumerate(field.arguments):
                if not isinstance(x, ast.StringLiteral):
                    yield ("ARRAY COUNT" if i == 3 and field.kind == "AREF" else field.kind), x
        elif not isinstance(field, ast.StringLiteral):
            yield ("MAG" if tuple(node.keywords) == GLOBAL else "LAYER"), field


def directional(args):
    return any(isinstance(arg, ast.GeometryOption) and arg.kind in {"X", "Y", "MAGX", "MAGY"} for arg in args)


def validate(v, node, scope):
    args = node.arguments
    global_mode = tuple(node.keywords) == GLOBAL
    keys = [x.kind for x in args if isinstance(x, ast.GeometryOption)]
    direction = directional(args)
    has_file = any(isinstance(x, ast.StringLiteral) for x in args[1:])
    explicit = next((k for k in keys if k in _FORMATS), None)
    seen = set()
    array = False
    pitch = substitutes = False
    for f in args:
        if not isinstance(f, ast.GeometryOption):
            continue
        k = f.kind
        role = ("FORMAT" if k in _FORMATS else "MODE" if k in _MODES else k.removesuffix(" ALL").removesuffix(" NOVIEW"))
        if role not in {"AREF", "SUBSTITUTE", "MAXIMUM PITCH"} and role in seen:
            v.error("semantic.directive.invalid_value", "Repeated or conflicting results option", f)
        seen.add(role)
        if k in {"SUBSTITUTE", "MAXIMUM PITCH"} and not array:
            v.error("semantic.directive.invalid_value", "Array geometry options require a preceding AREF", f)
        if k == "AREF":
            pitch = substitutes = False
        elif k == "MAXIMUM PITCH" and array:
            if pitch or substitutes:
                v.error("semantic.check_map.pitch_order", "One maximum pitch may precede the substitute polygons of an AREF", f)
            pitch = True
        elif k == "SUBSTITUTE":
            substitutes = True
        if (explicit == "ASCII" and k in {"PREFIX", "APPEND", "TEXTTAG", "PROPERTIES"} or
                explicit is not None and explicit != "OASIS" and k == "PSEUDO SNAPREDUCE"):
            v.error("semantic.check_map.option_format", "This map option is incompatible with the output format", f)
        if k == "PROPERTIES" and ("AREF" in keys or "AUTOREF" in keys):
            v.error("semantic.check_map.properties_array", "Array output cannot be combined with PROPERTIES", f)
        if k == "AUTOREF" and not f.arguments and f is not args[-1]:
            v.error("semantic.check_map.autoref_position", "AUTOREF without a prefix must be last", f)
        array = k in {"AREF", "MAXIMUM PITCH", "SUBSTITUTE"}
    if direction and (("PLACE" in keys or not isinstance(args[0], ast.GeometryOption)) if global_mode else
                      any(k in keys for k in ("MAG", "AREF", "AUTOREF"))):
        v.error("semantic.directive.invalid_value", "Directional magnification conflicts with this results option", node)
    if not global_mode:
        if explicit == "ASCII" and has_file:
            dest = next(x for x in args[1:] if isinstance(x, ast.StringLiteral))
            if dest.value.upper().startswith("PIPE "):
                v.error("semantic.check_map.option_format", "A pipe cannot receive ASCII map output", dest)
        if not has_file and any(k in keys for k in ("MAG", "MAGX", "MAGY", "PREC")):
            v.error("semantic.check_map.filename", "Per-map precision and magnification require an explicit filename", node)
        if "AUTOREF" in keys and ("AREF" in keys or "ASCII" in keys or "OASIS" in keys):
            v.error("semantic.directive.invalid_value", "AUTOREF requires GDS output and cannot be combined with AREF", node)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, value in fields(node):
        v._validate_value(value, scope, context="scalar")
        integer = role in {"LAYER", "ARRAY COUNT", "MAXIMUM RESULTS", "MAXIMUM VERTICES"}
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=integer)
        if "AREF" in seen and role in {"AREF", "SUBSTITUTE"}:
            v.output_numbers[id(value)] = x
        if not global_mode and role in {"PREC", "MAG", "MAGX", "MAGY"}:
            # Keep the value visible at this statement, not at the end of the deck.
            v.output_numbers[id(value)] = x if x is not None and x > 0 else None
        if x is None:
            continue
        if not integer:
            if role in {"X", "Y", "MAG", "MAGX", "MAGY", "PREC", "AREF"} and x <= 0:
                v.error("semantic.directive.invalid_value", "Expected a positive dimension or results factor", value)
            continue
        # Only valid integer operands can establish facts for other maps.
        integral = x.is_integer() and integral_operand(value, lookup)
        if role == "LAYER":
            limit = 65535 if {"GDS", "GDSII", "GDS2"}.intersection(keys) else 4294967295
            if not integral or not 0 <= x <= limit:
                v.error("semantic.directive.invalid_value", "Invalid output layer or datatype", value)
            elif "AREF" in seen or explicit is None and x > 65535:
                v.output_numbers[id(value)] = x
        elif role == "ARRAY COUNT":
            if not integral or x <= 0:
                v.error("semantic.directive.invalid_value", "Expected a positive integer array count", value)
        elif not integral or x < (4 if role == "MAXIMUM VERTICES" else 0):
            v.error("semantic.directive.invalid_value", "Invalid results or vertex count", value)
        else:
            v.output_numbers[id(value)] = x
