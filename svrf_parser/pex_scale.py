"""PEX coupling and resistance factors and pre-extraction magnification."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, reject_bracket_field, scalar_end
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


COUPLING = ("PEX", "SCALE", "COUPLING")
RESISTANCE = ("PEX", "SCALE", "RESISTANCE")
MAGNIFY = ("PEX", "MAGNIFY")
HEADS = {COUPLING, RESISTANCE, MAGNIFY}
_OPTIONS = {"SCALEX", "SCALEY", "PROPERTY", "BASE"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _error(p, i, message):
    # Claim a malformed continuation but leave the next definition or operation intact.
    token = p.tokens[i]
    if token.raw == "[":
        p.pos = i
        reject_bracket_field(p, "PEX scaling")
    end = i
    while p.tokens[end].type != T.NEWLINE and not _boundary(p, end):
        end += 1
    raise ParseError(message, token.line, token.col, token, recovery_end=end, recovery_limit=end)


def _name_end(p, i):
    # Do not let a dangling qualifier absorb a definition on the next row.
    end = i + 1
    while p.tokens[i].type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
        if p.tokens[end + 1].type not in NAME_PART_TYPES:
            _error(p, end, "Expected a qualified name")
        end += 2
    return end


def _name(p, i, end):
    t = p.tokens[i]
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _layer(p, i, *, first=False):
    end = _name_end(p, i)
    stop = _boundary(p, i)
    if first and stop:
        return None
    if stop or p.tokens[i].type not in {T.IDENT, T.STRING}:
        _error(p, i, "Expected an LVS layer name")
    return _name(p, i, end)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _OPTIONS) or _boundary(p, i)


def _factor(p, *, optional=False):
    i = p._next_non_newline_index()
    name_end = _name_end(p, i)
    if optional and _boundary(p, i):
        return None
    end = scalar_end(p, i, _reserved)
    if end is None:
        _error(p, i, "Expected a numeric scale factor")
    if end == name_end and end > i + 1:
        return _name(p, i, end)
    # Grouping cannot turn a keyword or a string into a numeric operand.
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _error(p, i, "Expected a numeric scale factor")
    return argument(p, _OPTIONS, "PEX", "a numeric scale factor", numeric=True)


def _option(p, key, *, factor=False):
    i = p._next_non_newline_index()
    if not head(p, i, {key}) or next_field_infix(p, i):
        _error(p, i, "Expected " + key)
    p.pos = i + 1
    values = [_factor(p)] if factor else []
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    command = tuple(words)
    i = p._next_non_newline_index()
    if command == MAGNIFY:
        if head(p, i, {"SCALEX"}):
            args = [_option(p, "SCALEX", factor=True), _option(p, "SCALEY", factor=True)]
        else:
            args = [_factor(p)]
        i = p._next_non_newline_index()
        if head(p, i, {"PROPERTY"}) and not next_field_infix(p, i):
            args.append(_option(p, "PROPERTY"))
    else:
        if command == COUPLING and head(p, i, {"BASE"}):
            _error(p, i, "Expected an LVS layer name before BASE")
        # Preserve the existing semantic minimums for both SCALE commands.
        layer = _layer(p, i, first=True)
        if layer is None:
            return ast.Directive(words, [], **p._loc(start))
        args = [layer]
        if command == COUPLING:
            i = p._next_non_newline_index()
            args.append(_option(p, "BASE") if head(p, i, {"BASE"}) else _layer(p, i))
        value = _factor(p, optional=command == RESISTANCE)
        if value is not None:
            args.append(value)
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _error(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    command = tuple(node.keywords)
    layers = 0 if command == MAGNIFY else 2 if command == COUPLING else 1
    for i, field in enumerate(node.arguments):
        if isinstance(field, ast.GeometryOption):
            for value in field.arguments:
                yield "scalar", value
        else:
            yield ("layer" if i < layers else "scalar"), field


def validate(v, node, scope):
    if not node.arguments or tuple(node.keywords) == RESISTANCE and len(node.arguments) == 1:
        v.error("semantic.directive.missing_argument", "Expected scale arguments", node)
        return
    magnify = tuple(node.keywords) == MAGNIFY
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for role, value in fields(node):
        if role == "layer":
            name = value.name if isinstance(value, ast.LayerRef) else value.value
            if not name:
                v.error(_INVALID, "Expected a nonempty LVS layer name", value)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, value, scope, named=True)
        else:
            v._validate_value(value, scope, context="scalar")
            x = constant_number(value, lookup=lookup, on_error=v.error)
            if magnify and x is not None and x <= 0:
                v.error(_INVALID, "Expected a positive PEX magnification", value)


def check_magnify(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != MAGNIFY:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex.duplicate_magnify", "PEX MAGNIFY may be specified only once", node)
        seen.add(region)
