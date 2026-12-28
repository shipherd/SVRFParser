"""Fieldsolver image boundaries and directional ground planes."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head
from .name_syntax import SpelledName
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T


HEAD = ("PEX", "FIELDSOLVER", "CELL_ARRAY")
HEADS = {HEAD}
_AXES = {"X", "Y", "Z"}
_SIDES = {"NEGATIVE", "POSITIVE"}
_IMAGES = {"REFLECTIVE", "PERIODIC"}
_LOCATIONS = {"BY_EXTENT", "BY_ENCLOSURE"}
_KEYS = _AXES | _SIDES | _IMAGES | _LOCATIONS | {"GROUND", "OPEN_BOUNDARY"}
_FUNCTIONS = PARSER_SPEC.table("function_like_names")
_INVALID = "semantic.directive.invalid_value"
_SHAPE = "semantic.directive.argument_shape"


def _reserved(p, i):
    return head(p, i, _KEYS) or directive_scalars.reserved(p, i)


def _paired_coordinate(p, i, key):
    # A sign between coordinates starts the second, but calls own their arguments.
    j = i
    while p.tokens[j].raw in {"+", "-", "!", "~"}:
        j = p._next_non_newline_index(j+1)
    end = None if _reserved(p, j) else atom_end(p, j)
    if (end is not None and p.tokens[j].type == T.IDENT and p.tokens[end].raw == "("
            and (p.tokens[end-1].end_offset == p.tokens[end].offset
                 or end == j+1 and p.tokens[j].value in _FUNCTIONS)):
        end = atom_end(p, end)
    if end is None:
        directive_scalars.issue(p, i, key + " requires a coordinate")
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            directive_scalars.issue(p, i, key + " requires a coordinate")
    try:
        return argument(p, _KEYS, key, "a coordinate", numeric=True, bp=50)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise


def _coordinate(p, key):
    i = directive_scalars.peek(p)
    if key == "GROUND":
        value = directive_scalars.read(p, i, key, "a coordinate", _reserved)
    else:
        value = _paired_coordinate(p, i, key)
    quoted = False
    for j in range(i + 1, p.pos):
        if p.tokens[j].type == T.STRING:
            if not closed_string(p.tokens[j].raw):
                directive_scalars.issue(p, j, "Unterminated name in CELL_ARRAY")
            quoted = True
    if quoted and key != "GROUND":
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, args, choices, required=False):
    i = directive_scalars.peek(p)
    if not head(p, i, choices) or directive_scalars.boundary(p, i, field=True):
        if required:
            directive_scalars.issue(p, i, "Expected " + " or ".join(sorted(choices)) + " in CELL_ARRAY")
        return None
    key = p.tokens[i].value
    p.pos = i + 1
    count = 2 if key in _LOCATIONS else 1 if key == "GROUND" else 0
    values = [_coordinate(p, key) for _ in range(count)]
    args.append(p._finish_node(ast.GeometryOption(key, values), i))
    return key


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    axis = _option(p, args, _AXES, required=True)
    side = _option(p, args, _SIDES, required=axis == "Z")
    modes = _IMAGES if axis != "Z" else set()
    if side:
        modes = modes | {"GROUND"}
    for clause in range(2 if side else 1):
        if clause and not _option(p, args, _SIDES - {side}):
            break
        if _option(p, args, modes, required=True) != "GROUND":
            _option(p, args, _LOCATIONS)
            _option(p, args, {"OPEN_BOUNDARY"})
    i = directive_scalars.peek(p)
    if not directive_scalars.boundary(p, i):
        directive_scalars.issue(p, i, "Unexpected field in PEX FIELDSOLVER CELL_ARRAY")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        for value in option.arguments:
            yield "scalar", value


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    plane = None
    for i, option in enumerate(node.arguments):
        if not option.arguments:
            continue
        values = []
        for field in option.arguments:
            v._validate_value(field, scope, context="scalar")
            values.append(constant_number(field, lookup=lookup, on_error=v.error, require_finite=True))
        if option.kind == "BY_EXTENT":
            lo, hi = values
            if lo is not None and hi is not None and lo > hi:
                v.error(_INVALID, "Maximum extent is below the minimum", option.arguments[1])
        elif option.kind == "GROUND":
            # Actual design extents are unavailable, but the planes must enclose a nonempty interval.
            value, = values
            if plane is not None and value is not None:
                lo, hi = (plane, value) if node.arguments[i-1].kind == "POSITIVE" else (value, plane)
                if lo >= hi:
                    v.error(_INVALID, "Ground planes must be strictly ordered", option.arguments[0])
            plane = value


def finish(v, statements):
    seen = {axis: set() for axis in _AXES}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != HEAD:
            continue
        axis = node.arguments[0]
        owners = seen[axis.kind]
        level = coverage(owners, region)
        if level:
            (v.error if level == 2 else v.warning)(_SHAPE, "Repeated CELL_ARRAY axis", axis)
        owners.add(region)
