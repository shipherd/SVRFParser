"""Per-layer in-die resistance tables and density-based thickness coefficients."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, ascii_name_key, name_from_span, spelled_name
from .offgrid import layer_type
from .pex_resistance_parameters import _sheet_layer
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T


HEAD = ("PARASITIC", "VARIATION")
HEADS = {HEAD}
_TABLES = {"SHEET", "WIDTH", "RHO"}
_PROPERTIES = _TABLES | {"THICKNESS"}
_ROW = ("SPACE", "DRAWN_WIDTH", "VALUE")
_KEYS = _PROPERTIES.union(_ROW)
_CMP = PARSER_SPEC.table("comparison_symbols")
_INVALID = "semantic.directive.invalid_value"
_INTERVAL = "semantic.pex.variation_interval"


def _boundary(p, i, *, operand=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if op is None or not head(p, op, p._segmenter.config.infix_words):
            return False
    elif next_field_infix(p, i, _KEYS):
        op = atom_end(p, i)
    else:
        return False
    # A complete prefix operation following a required value owns both its inputs.
    if operand and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op+1))
        if right is not None and atom_end(p, right) is not None and not p._field_starts_statement(right):
            return False
    return True


def _dangling(p, i):
    if p.tokens[i].type in NAME_PART_TYPES:
        j = p._next_non_newline_index(i+1)
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                return j
            j = p._next_non_newline_index(j+2)
    return None


def _issue(p, i, message, braced=False):
    end = i
    while True:
        if (sep := _dangling(p, end)) is not None:
            end = sep
        elif _boundary(p, end):
            if braced and p.tokens[end].raw == "}":
                end += 1
            break
        elif p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, end):
    p.pos = end
    if p.tokens[i].type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, operand=True)


def _scalar(p, key, braced=False):
    i = p._next_non_newline_index()
    if (sep := _dangling(p, i)) is not None:
        _issue(p, sep, "Expected a qualified name", braced)
    # A sign separates the two thickness coefficients. Group sums explicitly.
    positional = key == "THICKNESS"
    ops = {"*", "/", "%", "^"} if positional else {"+", "-", "*", "/", "%", "^"}
    if (p.tokens[i].type == T.NUMBER and p.tokens[p._next_non_newline_index(i+1)].raw not in ops
            and not _boundary(p, i, operand=True)):
        p.pos = i + 1
        return p._finish_node(ast.NumberLiteral(p.tokens[i].value), i)
    if positional and p.tokens[i].type == T.IDENT and not _reserved(p, i):
        end = atom_end(p, i)
        if end is not None and p.tokens[end].raw in {"+", "-"}:
            return _name(p, i, end)
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in ops:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value", braced)
    if p.tokens[i].type == T.IDENT and end == atom_end(p, i):
        return _name(p, i, end)
    quoted = False
    for j in range(i+1, end):
        quoted |= p.tokens[j].type == T.STRING
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, key + " requires a numeric value", braced)
    value = argument(p, _KEYS, key, "a numeric value", numeric=True, bp=36 if positional else 35)
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _table(p, braced):
    fields = []
    while True:
        for key in _ROW:
            i = p._next_non_newline_index()
            if not head(p, i, {key}) or next_field_infix(p, i, _KEYS):
                _issue(p, i, "Expected " + key + " in PARASITIC VARIATION", braced)
            p.pos = i + 1
            if key == "VALUE":
                values = [_scalar(p, key, braced)]
            else:
                values = []
                j = p._next_non_newline_index()
                while p.tokens[j].raw in _CMP:
                    p.pos = j + 1
                    value = _scalar(p, key, braced)
                    values.append(p._finish_node(ast.Constraint(p.tokens[j].raw, value), j))
                    j = p._next_non_newline_index()
                if not values:
                    _issue(p, j, "Expected an interval after " + key, braced)
            fields.append(p._finish_node(ast.GeometryOption(key, values), i))
        i = p._next_non_newline_index()
        if not head(p, i, {"SPACE"}) or next_field_infix(p, i, _KEYS):
            break
    if braced:
        if p.tokens[i].raw != "}":
            _issue(p, i, "Expected '}' after variation table", True)
        p.pos = i + 1
    return fields


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if (sep := _dangling(p, i)) is not None:
        _issue(p, sep, "Expected a qualified name")
    if _boundary(p, i):
        return ast.Directive(words, [], **p._loc(start))
    if p.tokens[i].type not in {T.IDENT, T.STRING} or head(p, i, _KEYS):
        _issue(p, i, "Expected a variation layer")
    layer = _name(p, i, atom_end(p, i))
    i = p._next_non_newline_index()
    key = p.tokens[i].value
    # A property followed by a table brace looks like a named rule to generic lookahead.
    braced = False
    if p.tokens[i].type == T.IDENT and key in _TABLES:
        opening = p._next_non_newline_index(i+1)
        if p.tokens[opening].raw == "{":
            first = p._next_non_newline_index(opening+1)
            braced = p.tokens[first].type == T.EOF or p.tokens[first].raw == "}" or not _boundary(p, first)
    if not braced and (not head(p, i, _PROPERTIES) or next_field_infix(p, i, _KEYS)):
        _issue(p, i, "Expected SHEET, WIDTH, RHO or THICKNESS")
    p.pos = opening + 1 if braced else i + 1
    values = [_scalar(p, key), _scalar(p, key)] if key == "THICKNESS" else _table(p, braced)
    prop = p._finish_node(ast.GeometryOption(key, values), i)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PARASITIC VARIATION")
    return ast.Directive(words, [layer, prop], **p._loc(start))


def fields(node):
    if not node.arguments:
        return
    layer, prop = node.arguments
    yield "layer", layer
    if prop.kind == "THICKNESS":
        for value in prop.arguments:
            yield "scalar", value
    else:
        for field in prop.arguments:
            for arg in field.arguments:
                yield "scalar", arg.value if isinstance(arg, ast.Constraint) else arg


def _interval(v, field, number):
    # At an equal endpoint, open upper < closed < open lower.
    low, high = (0, 1), (float("inf"), 0)
    sides = set()
    known = True
    for c in field.arguments:
        x = number(c.value)
        lower = c.op.startswith(">")
        if c.op in {"==", "!="} or lower in sides:
            v.error(_INTERVAL, "Expected one lower or upper bound per side", c)
            known = False
        elif x is None:
            known = False
        elif x < 0 or x == 0 and c.op != ">":
            v.error(_INVALID, "Expected a positive variation threshold", c)
            known = False
        elif lower:
            low = (x, int(c.op == ">"))
        else:
            high = (x, -int(c.op == "<"))
        sides.add(lower)
    if known:
        if low < high:
            return low, high
        v.error(_INTERVAL, "Expected a nonempty, nonsingleton interval", c)
    return None


def _overlap(v, rows):
    if len(rows) < 2:
        return
    # Sweep the less repetitive axis, stopping at the first conflicting pair.
    axis = int(all(r[0][0] == rows[0][0][0] for r in rows))
    rows.sort(key=lambda r: r[axis][0])
    for i, row in enumerate(rows):
        lo, hi = row[1-axis]
        for j in range(i+1, len(rows)):
            other = rows[j]
            if row[axis][1] < other[axis][0]:
                break
            if lo <= other[1-axis][1] and other[1-axis][0] <= hi:
                site = max(row[2], other[2], key=lambda n: n.start_offset)
                v.error("semantic.pex.variation_overlap", "Overlapping variation rules", site)
                return


def _text(layer):
    return layer.name if isinstance(layer, ast.LayerRef) else layer.value


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a variation layer", node)
        return
    layer, prop = node.arguments
    name = _text(layer)
    if not name:
        v.error(_INVALID, "Expected a nonempty layer name", layer)
    else:
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error("semantic.pex.polygon", "Expected a polygon layer", layer)

    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)

    def number(value):
        v._validate_value(value, scope, context="scalar")
        return constant_number(value, lookup=lookup, on_error=v.error)

    if prop.kind == "THICKNESS":
        for value in prop.arguments:
            number(value)
        return
    rows = []
    for i in range(0, len(prop.arguments), 3):
        space, width, value = prop.arguments[i:i+3]
        x, y = _interval(v, space, number), _interval(v, width, number)
        if x and y:
            rows.append((x, y, space))
        scalar, = value.arguments
        result = number(scalar)
        if prop.kind == "SHEET" and result is not None and result < 0:
            v.error(_INVALID, "SHEET value must be nonnegative", scalar)
    _overlap(v, rows)


def finish(v, statements):
    models, uses = {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words in {("RESISTANCE", "SHEET"), ("RESISTANCE", "RHO")}:
            name = _sheet_layer(node.arguments)
            if name:
                models.setdefault(name, set()).add(region)
        elif words == HEAD:
            uses.append((node.arguments[0], region))
    for layer, region in uses:
        name = ascii_name_key(_text(layer))
        level = coverage(models.get(name, ()), region)
        if name and level < 2:
            (v.error if level == 0 else v.warning)(
                "semantic.pex.variation_model", "Variation requires a layer resistance model", layer)
