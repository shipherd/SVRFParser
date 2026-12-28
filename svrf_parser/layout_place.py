"""LAYOUT PLACE CELL database header and ordered cell placements."""

from . import ast, directive_scalars
from .command_dictionary import match_tokens
from .layout_inputs import PATH, _input_name_end
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import name_from_span, spelled_name
from .preprocessor_guards import compatible, configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("LAYOUT", "PLACE", "CELL")}
_FORMATS = {"GDSII", "GDS", "GDS2", "OASIS"}
_KEYS = _FORMATS | {"PREC", "EMPTY"}
_FIELDS = ("magnification", "angle", "reflection", "x coordinate", "y coordinate")
_INVALID = "semantic.directive.invalid_value"


def _key(p, i):
    if head(p, i, _KEYS) and p._compact_field_end(i, path=True) == i + 1:
        return p.tokens[i].value
    return None


def _boundary(p, i, *, path=False, required=False):
    # A command word can be the first component of a compact name.
    if (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and not p._field_definition(i) and p._compact_field_end(i, path=path) > i+1):
        return False
    return directive_scalars.boundary(p, i, field=required)


def _name(p, label, *, path=False):
    i = p._next_non_newline_index()
    end = _input_name_end(p, i, path)
    token = p.tokens[i]
    if end is None or _key(p, i) or _boundary(p, i, path=path, required=True):
        directive_scalars.issue(p, i, "Expected " + label + " in LAYOUT PLACE CELL")
    p.pos = end
    if token.type == T.STRING:
        return p._finish_node(ast.StringLiteral(token.value), i)
    return p._finish_node(ast.TraceName("".join(t.raw for t in p.tokens[i:end])), i)


def _value(p, label, *, literal=False):
    # Signs belong to the following field: adjacent coordinates are not a
    # subtraction expression, and negative coordinates are not parenthesized.
    i = directive_scalars.peek(p)
    sign = p.tokens[i].raw
    j = i
    if sign in {"+", "-"}:
        p.pos = i + 1
        j = directive_scalars.peek(p)
    token = p.tokens[j]
    if directive_scalars.boundary(p, j, field=True):
        # A partial command or a bare measurement name (e.g. ANGLE) can be
        # a variable in a required field, but not a whole following statement.
        if (j != p.pos or token.type != T.IDENT or p._field_definition(j)
                or not p._field_starts_statement(j) or next_field_infix(p, j)
                or (match_tokens(p.tokens, j) and token.value not in p._segmenter.config.measurement_ops)):
            directive_scalars.issue(p, j, "LAYOUT PLACE CELL requires " + label)
        if literal or i != j:
            p._field_error("Expected " + label + " in LAYOUT PLACE CELL", i)
    if token.type == T.NUMBER:
        value = ast.NumberLiteral(-token.value if sign == "-" else token.value)
        p.pos = j + 1
    elif not literal and j == i and token.type == T.IDENT and not _key(p, i):
        end = atom_end(p, i)
        if end is None:
            directive_scalars.issue(p, i, "Expected a qualified name")
        name = name_from_span(p.tokens, i, end)
        value = ast.LayerRef(name if end == i+1 else spelled_name(p.tokens, i, end, name))
        p.pos = end
    else:
        directive_scalars.issue(p, i, "Expected " + label + " in LAYOUT PLACE CELL")
    return p._finish_node(value, i)


def _option(p, args, choices):
    i = p._next_non_newline_index()
    key = _key(p, i)
    if key not in choices:
        return False
    p.pos = i + 1
    values = []
    if key == "PREC":
        # GeometryOption prints a negative scalar in parentheses. Keep the
        # underlying literal available for the positivity diagnostic.
        grouped = p._take_field_token(T.SYMBOL, "(")
        values.append(_value(p, "precision", literal=True))
        if grouped and not p._take_field_token(T.SYMBOL, ")"):
            directive_scalars.issue(p, p._next_non_newline_index(), "Expected ')' after placement precision")
    args.append(p._finish_node(ast.GeometryOption(key, values), i))
    return True


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = [_name(p, "a filename", path=True)]
    _option(p, args, _FORMATS)
    _option(p, args, {"PREC"})
    args.append(_name(p, "a top cell"))
    empty = _option(p, args, {"EMPTY"})
    if not empty:
        while True:
            args.append(_name(p, "a placed cell"))
            for label in _FIELDS:
                args.append(_value(p, label, literal=label == "reflection"))
            if _boundary(p, p._next_non_newline_index()):
                break
    elif not _boundary(p, i := p._next_non_newline_index()):
        directive_scalars.issue(p, i, "Unexpected field after LAYOUT PLACE CELL")
    return ast.Directive(words, args, **p._loc(start))


def _check_name(v, name):
    if isinstance(name, ast.StringLiteral) and not name.value:
        v.error(_INVALID, "Expected a nonempty placement name", name)


def validate(v, node, scope):
    if not scope.lexical_owners:
        v.layout_place_paths.add(scope.branch_path)
    args = node.arguments
    _check_name(v, args[0])
    top = 1
    while isinstance(args[top], ast.GeometryOption):
        option = args[top]
        if option.kind == "PREC" and option.arguments[0].value <= 0:
            v.error(_INVALID, "Expected a positive placement precision", option.arguments[0])
        top += 1
    _check_name(v, args[top])
    if isinstance(args[top+1], ast.GeometryOption):
        return
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for i in range(top+1, len(args), 6):
        _check_name(v, args[i])
        mag, angle, reflection, x, y = args[i+1:i+6]
        for value in (mag, angle, x, y):
            v._validate_value(value, scope, context="scalar")
        factor = constant_number(mag, lookup=lookup, on_error=v.error)
        if factor is not None and factor <= 0:
            v.error(_INVALID, "Expected a positive placement magnification", mag)
        if not isinstance(reflection.value, int) or reflection.value not in (0, 1):
            v.error(_INVALID, "Placement reflection must be the integer 0 or 1", reflection)


def _filename(site):
    return site.value if isinstance(site, ast.StringLiteral) else site.name


def finish(v, statements):
    outputs = {}
    enabled = set()
    inputs = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            site = args[0]
            if not (name := _filename(site)):
                continue
            prior = outputs.setdefault(name, set())
            if level := coverage(prior, region):
                report = v.error if level == 2 else v.warning
                report("semantic.layout_place.duplicate_filename", "Repeated placement output filename", site)
            prior.add(region)
        elif words == PATH and args and isinstance(args[0], ast.LayoutInputFile):
            inputs.append((args[0].path, region))
        elif words[:4] == ("LAYOUT", "USE", "DATABASE", "PRECISION"):
            mode = node.keywords[4:] + args
            if mode == ["YES"] and type(mode[0]) is str:
                enabled.add(region)

    # The input, output and precision setting must coexist, in any source order.
    for site, region in inputs:
        owners = outputs.get(_filename(site))
        if owners and any(compatible(r, region) and coverage(owners, region, within=r) for r in enabled):
            definite = coverage(enabled, region) == coverage(owners, region) == 2
            report = v.error if definite else v.warning
            report("semantic.layout_place.database_precision",
                   "The first layout input cannot be a placement output when using database precision", site)
