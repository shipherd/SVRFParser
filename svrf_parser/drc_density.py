"""Global DRC density settings, independent of individual DENSITY operations."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .offgrid import layer_type
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("DRC", "DENSITY")}
_FILTER = "INSIDE OF LAYER FILTER"
_PREFIX = "FILE PREFIX"
_KEYS = {"INTERSECTING", "INSIDE", "FILE", "PRINT"}
_SWITCH = {"YES", "NO"}
_INVALID = "semantic.directive.invalid_value"


def _inside_of(p, i):
    return head(p, i, {"INSIDE"}) and head(p, p._next_non_newline_index(i + 1), {"OF"})


def _infix(p, i, operand=False):
    if p.tokens[i].raw == "(":
        op = atom_end(p, i)
        return op is not None and head(p, op, p._segmenter.config.infix_words)
    if not next_field_infix(p, i):
        return False
    op = atom_end(p, i)
    if _inside_of(p, op):
        return False
    # In "value AND a b", AND has its own two operands.
    if operand and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op + 1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _boundary(p, i, operand=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or _infix(p, i, operand)):
        return True
    if t.type != T.IDENT or p._compact_field_end(i, path=True) != i + 1:
        return False
    if t.value == "INSIDE":
        return head(p, p._next_non_newline_index(i + 1), {"CELL", "EDGE"})
    return p._field_starts_statement(i)


def _layer_declaration(p, i):
    # An incomplete INSIDE OF must not consume a following LAYER name number.
    name = p._next_non_newline_index(i + 1)
    if head(p, name, {"FILTER"}) or p.tokens[name].type not in NAME_PART_TYPES:
        return False
    end = atom_end(p, name)
    return end is not None and p.tokens[p._next_non_newline_index(end)].type == T.NUMBER


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif _inside_of(p, end):
            end = p._next_non_newline_index(end + 1) + 1
            for word in ("LAYER", "FILTER"):
                j = p._next_non_newline_index(end)
                if not head(p, j, {word}) or word == "LAYER" and _layer_declaration(p, j):
                    break
                end = j + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _layer(p, i):
    t = p.tokens[i]
    end = i + 1
    # A trailing separator must not qualify the next statement's first word.
    while t.type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
        separator = p.tokens[end]
        if (p.tokens[end + 1].type not in NAME_PART_TYPES
                or p.tokens[end - 1].end_offset == separator.offset
                and separator.end_offset != p.tokens[end + 1].offset):
            _issue(p, end, "Incomplete qualified layer name")
        end += 2
    if t.type not in NAME_PART_TYPES or head(p, i, _KEYS) or _boundary(p, i, operand=True):
        _issue(p, i, "Expected a density filter layer")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated quoted layer name")
    if t.type == T.NUMBER:
        layer = ast.NumberLiteral(t.value)
    elif t.type == T.STRING and end == i + 1:
        layer = ast.StringLiteral(t.value)
    else:
        layer = ast.LayerRef(spelled_name(p.tokens, i, end, name_from_span(p.tokens, i, end)))
    p.pos = end
    return p._finish_node(layer, i)


def _prefix(p, i):
    t = p.tokens[i]
    end = i + 1 if t.type in {T.STRING, T.EOF} else p._compact_field_end(i, path=True)
    if p.tokens[end - 1].raw in {":", "::"}:
        _issue(p, end - 1, "Incomplete density file prefix")
    if _boundary(p, i, operand=True) or end == i + 1 and head(p, i, _KEYS):
        _issue(p, i, "Expected a density file prefix")
    value = p._literal_field(path=True)
    if value is None or t.type == T.STRING and not closed_string(t.raw):
        _issue(p, i, "Expected a density file prefix")
    field = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(field, i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index()):
        if not head(p, i, _KEYS):
            _issue(p, i, "Unexpected field in DRC DENSITY")
        key = p.tokens[i].value
        p.pos = i + 1
        if key in {"INSIDE", "FILE"}:
            key = _FILTER if key == "INSIDE" else _PREFIX
            for word in key.split()[1:]:
                j = p._next_non_newline_index()
                if not head(p, j, {word}) or word == "LAYER" and _layer_declaration(p, j):
                    _issue(p, j, "Expected " + word + " in " + key)
                p.pos = j + 1
            j = p._next_non_newline_index()
            value = _layer(p, j) if key == _FILTER else _prefix(p, j)
        else:
            j = p._next_non_newline_index()
            if not head(p, j, _SWITCH) or _infix(p, j, operand=True):
                _issue(p, j, "Expected YES or NO after " + key)
            p.pos = j + 1
            value = p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j)
        args.append(p._finish_node(ast.GeometryOption(key, [value]), i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        yield ("layer" if option.kind == _FILTER else "literal"), option.arguments[0]


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a DRC DENSITY setting", node)
    for role, operand in fields(node):
        if isinstance(operand, ast.StringLiteral) and not operand.value:
            v.error(_INVALID, "Expected a nonempty density operand", operand)
        elif role == "layer":
            if not isinstance(operand, ast.NumberLiteral):
                name = operand.name if isinstance(operand, ast.LayerRef) else operand.value
                v._warn_unknown_layer("semantic.reference.undefined", name, operand, scope, named=True)
            if layer_type(v, scope, operand) in {"edge", "error", "invalid"}:
                v.error("semantic.drc_density.polygon", "Expected a polygon filter layer", operand)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        for option in node.arguments:
            owners = seen.setdefault(option.kind, set())
            level = coverage(owners, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.drc_density.duplicate", "Repeated DRC DENSITY setting", option)
            owners.add(region)
