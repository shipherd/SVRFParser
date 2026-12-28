"""Input exception controls: name-specific levels, RDB eligibility and field roles."""

from . import ast
from .measurement_fields import argument, head, no_extra_field, phrase
from .numeric_expression import integral_operand
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

SEVERITY = ("LAYOUT", "INPUT", "EXCEPTION", "SEVERITY")
DATABASE = ("LAYOUT", "INPUT", "EXCEPTION", "RDB")
HEADS = {SEVERITY, DATABASE}

# Each row gives the highest level and a bit per level that can write to an RDB.
_GROUPS = (
    (2, 0, """AREF_ANGLED AREF_DIAGONAL AREF_PLACEMENT AREF_UNPLACED REPETITION_TYPE_8_9_10_11
        EXCLUDE_CELL_NAME EXPAND_CELL EXTENT_CELL INSIDE_CELL MISSING_REFERENCE RENAME_CELL TOP_CELL_CHOSEN
        TOP_CELL_MULTIPLE LAYER_DIRECTORY DATATYPE_MAP_SOURCE DATATYPE_MAP_TARGET LAYOUT_MULTIGON_LAYER
        MALFORMED_MULTIGON XGEOMETRY_UNSUPPORTED END_RECORD_BEFORE_END_OF_FILE XELEMENT_UNSUPPORTED
        XNAME_UNSUPPORTED PATH_BIG PATH_SNAP PATH_WIDTH_ABSOLUTE PLACEMENT_ANGLE_ABSOLUTE
        PLACEMENT_MAGNIFICATION_ABSOLUTE PLACEMENT_MAGNIFICATION_NONPOSITIVE PLACEMENT_MAGNIFIED
        LAYOUT_POLYGON POLYGON_IS_RECTANGLE CELLNAME_NSTRING PROPNAME_NSTRING TEXTSTRING_ASTRING
        LAYOUT_TEXT TEXT_BIG TEXT_DEGENERATE METRIC_INPUT_FILE METRIC_RULE_FILE PRECISION_INPUT_FILE
        PRECISION_LAYOUT PRECISION_RULE_FILE"""),
    (2, 3, """ARRAY_PITCH_ZERO CIRCLE_RADIUS_ZERO CTRAPEZOID_AREA_ZERO CTRAPEZOID_DEGENERATE
        TRAPEZOID_AREA_ZERO TRAPEZOID_DEGENERATE PATH_DEGENERATE PATH_EXTENSION PATH_NONSIMPLE
        PATH_SPIKE PATH_WIDTH_ODD PLACEMENT_MULTIPLE POLYGON_ACUTE POLYGON_AREA_ZERO
        POLYGON_DEGENERATE POLYGON_NONSIMPLE POLYGON_NOT_CLOSED POLYGON_SPIKE RECTANGLE_SIDE_ZERO"""),
    (3, 0, "TEXT_LENGTH"),
    (4, 0, "CIRCLE DUPLICATE_CELL LAYER_BUMP_DUPLICATE"),
    (4, 3, "PATH_WIDTH_ZERO"),
    (4, 15, "BOX_RECORD NODE_RECORD PATH_ANGLED PATH_COINCIDENT PATH_EXTENSION_MULTIPLE PATH_VARIABLE PATH_WIDTH_MULTIPLE"),
    (4, 27, "PATH_ENDSEGMENT_SHORT PATH_NONORIENTABLE POLYGON_NONORIENTABLE"),
    (6, 0, "EMPTY_BASE_LAYER EMPTY_LAYER UNUSED_DATA"),
    (6, 15, "PATH_ACUTE"),
    (6, 63, "PATH_NEGATIVE"),
    (7, 0, "LAYER_OVER_BUMP"),
    (8, 447, "PATH_CIRCULAR"),
)
LEVELS = {name: (last, rdb) for last, rdb, names in _GROUPS for name in names.split()}
LEVELS["MAGNIFICATION AUTO"] = (2, 0)
RESERVED = {"LAYER_BUMP_DUPLICATE": {2, 3}, "PATH_WIDTH_ZERO": {3}}
PATH_BLOCKED = {"PATH_NONORIENTABLE": {4}, "PATH_ENDSEGMENT_SHORT": {3, 4},
                "PATH_ACUTE": {5, 6}, "PATH_NEGATIVE": {0, 3}}
_OPTIONS = {"BY", "TOP", "CELL", "EXIT", "MAG"}
_PREFIX = "semantic.layout_exception."


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    op = " ".join(words)
    if tuple(words) == SEVERITY:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type != T.IDENT or p._field_definition(i) or i != p.pos and p._field_starts_statement(i):
            p._field_error("Expected an exception name", i)
        p.pos = i + 1
        name = t.value
        if name == "MAGNIFICATION" and p._take_field_token(T.IDENT, "AUTO"):
            name += " AUTO"
        args.append(p._finish_node(ast.LayerRef(name), i))
        args.append(argument(p, {"RDB"}, op, "a severity level", numeric=True, keep_next=True))
        i = p._next_non_newline_index()
        if head(p, i, {"RDB"}):
            p.pos = i + 1
            j = p._next_non_newline_index()
            label = None if p._field_starts_statement(j) or p._segmenter.starts_infix_line(j) else p._located_literal_field(path=False)
            args.append(p._finish_node(ast.GeometryOption("RDB", [label] if label else []), i))
    else:
        args.append(p._located_literal_field(path=True, required="Expected an exception database filename"))
        while head(p, i := p._next_non_newline_index(), _OPTIONS):
            key = p.tokens[i].value
            p.pos = i + 1
            values = []
            if key == "BY":
                j = p._next_non_newline_index()
                if not head(p, j, {"CELL", "LAYER", "EXCEPTION"}):
                    p._field_error("BY requires CELL, LAYER or EXCEPTION", j)
                key += " " + p.tokens[j].value
                p.pos = j + 1
            elif key == "MAG":
                values.append(argument(p, _OPTIONS, op, "a magnification", numeric=True, keep_next=True))
            else:
                tail = "NONEMPTY" if key == "EXIT" else "SPACE"
                phrase(p, (tail,), key)
                key += " " + tail
            args.append(p._finish_node(ast.GeometryOption(key, values), i))
    no_extra_field(p, op)
    return ast.Directive(keywords=words, arguments=args, **p._loc(start))


def scalars(node):
    if tuple(node.keywords) == SEVERITY:
        yield node.arguments[1]
    else:
        for opt in node.arguments[1:]:
            if opt.kind == "MAG":
                yield opt.arguments[0]


def validate(v, node, scope):
    args = node.arguments
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    if tuple(node.keywords) == SEVERITY:
        name = args[0].name
        value = args[1]
        domain = LEVELS.get(name)
        if domain is None:
            v.error(_PREFIX + "unknown_name", "Unknown input exception name", args[0])
        v._validate_value(value, scope, context="scalar")
        n = constant_number(value, lookup=lookup, on_error=v.error)
        if n is not None and (not n.is_integer() or not integral_operand(value, lookup)
                              or n < 0 or n in RESERVED.get(name, ()) or domain and n > domain[0]):
            v.error(_PREFIX + "level", "Severity must be an integer in the range for this exception", value)
        elif domain:
            if len(args) > 2 and (not domain[1] or n is not None and not (domain[1] & (1 << int(n)))):
                v.error(_PREFIX + "rdb_level", "This exception and severity cannot write to an RDB", args[2])
            if v.preservation and n in PATH_BLOCKED.get(name, ()):
                v.preservation.block_path(node, v.symbol_table.guards.resolve(scope.branch_path))
        return
    if not args[0].value:
        v.error(_PREFIX + "filename", "Expected a nonempty exception database filename", args[0])
    seen = set()
    for opt in args[1:]:
        role = "space" if opt.kind.endswith(" SPACE") else opt.kind.split()[0]
        if role in seen:
            v.error(_PREFIX + "option", "Repeated or conflicting exception database option", opt)
        seen.add(role)
        if role == "MAG":
            value = opt.arguments[0]
            v._validate_value(value, scope, context="scalar")
            n = constant_number(value, lookup=lookup, on_error=v.error)
            if n is not None and n <= 0:
                v.error(_PREFIX + "magnification", "Database magnification must be positive", value)
