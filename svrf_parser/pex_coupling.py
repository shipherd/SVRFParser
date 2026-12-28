"""TSV coupling requests and 3D field solver settings."""

from . import ast, directive_scalars, pex_netlist
from .exceptions import ParseError
from .numeric_expression import integral_operand, literal_decimal
from .measurement_fields import argument, atom_end, head, scalar_end
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

COUPLING = ("PEX", "3DIC", "COUPLING")
REFERENCE = ("PEX", "3DREFERENCE")
HEADS = {COUPLING, REFERENCE}

_MODES = {"ANALOG", "DIGITAL"}
_COUPLING_KEYS = _MODES | {"MAXDISTANCE"}
_COUNTS = {"GRID_SIZE", "ITERATION_LIMIT", "REGRID_LIMIT"}
_SETTINGS = _COUNTS | {"ITERATION_TOLERANCE", "REGRID_ABORT_FACTOR", "REGRID_MULTIPLIER"}
_INVALID = "semantic.directive.invalid_value"


def _recovery_end(p, end):
    # Keep wrapped options with a malformed expression, including nested fields.
    end = p._next_non_newline_index(end)
    while not directive_scalars.boundary(p, end):
        after = end + 1
        if p.tokens[end].raw == "[":
            after = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            after = atom_end(p, end) or after
        end = p._next_non_newline_index(after)
    return end


def _layer(p):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    end = atom_end(p, i)
    if t.type not in {T.IDENT, T.STRING} or end is None:
        directive_scalars.issue(p, i, "Expected a TSV layer name")
    if t.type == T.IDENT:
        end = max(end, p._compact_field_end(i))
    if end == i + 1 and head(p, i, _COUPLING_KEYS):
        directive_scalars.issue(p, i, "Expected a TSV layer name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = "".join(t.raw for t in p.tokens[i:end] if t.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(name), i)


def _option(p, i, keys):
    key = p.tokens[i].value
    p.pos = i + 1
    fields = []
    if key != "ANALOG":
        j = p._next_non_newline_index()

        def reserved(p, j):
            # A compact dollar name can itself spell a statement keyword.
            t = p.tokens[j]
            if t.raw == "$" and p.tokens[j+1].type == T.IDENT and t.end_offset == p.tokens[j+1].offset:
                return p._field_definition(j+1)
            return head(p, j, keys) or directive_scalars.reserved(p, j)

        # The expression parser also continues across an operator-led line.
        end = scalar_end(p, j, reserved)
        while end is not None and p.tokens[end].type == T.NEWLINE:
            op = p._next_non_newline_index(end)
            if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
                break
            end = scalar_end(p, p._next_non_newline_index(op + 1), reserved)
        if end is None:
            directive_scalars.issue(p, j, key + " requires a numeric value")
        try:
            fields.append(argument(p, keys, key, "a numeric value", numeric=True))
        except ParseError as error:
            error.recovery_end = error.recovery_limit = _recovery_end(p, end)
            raise
    return p._finish_node(ast.GeometryOption(key, fields), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    # Leave an entirely empty request to the existing missing-argument check.
    if directive_scalars.boundary(p, i):
        return ast.Directive(words, args, **p._loc(start))
    if tuple(words) == COUPLING:
        args.append(_layer(p))
        i = p._next_non_newline_index()
        if not head(p, i, _MODES) or directive_scalars.boundary(p, i):
            directive_scalars.issue(p, i, "Expected ANALOG or DIGITAL")
        args.append(_option(p, i, _COUPLING_KEYS))
        i = p._next_non_newline_index()
        if not head(p, i, {"MAXDISTANCE"}) or directive_scalars.boundary(p, i):
            directive_scalars.issue(p, i, "Expected MAXDISTANCE")
        args.append(_option(p, i, _COUPLING_KEYS))
    else:
        while head(p, i := p._next_non_newline_index(), _SETTINGS) and not directive_scalars.boundary(p, i):
            args.append(_option(p, i, _SETTINGS))
    i = p._next_non_newline_index()
    if not directive_scalars.boundary(p, i):
        directive_scalars.issue(p, i, "Unexpected option in " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _multiplier_in_range(value):
    # A multiplier just below one can round up to one.
    exact = literal_decimal(value)
    return exact is None or exact >= 1


def validate(v, node, scope):
    args = node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected arguments for " + " ".join(node.keywords), node)
        return
    if tuple(node.keywords) == COUPLING:
        layer, *args = args
        if isinstance(layer, ast.StringLiteral) and not layer.value:
            v.error(_INVALID, "Expected a nonempty TSV layer name", layer)

    seen = set()
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for opt in args:
        key = opt.kind
        if key in seen:
            v.error("semantic.directive.argument_shape", "Repeated 3DREFERENCE option", opt)
        seen.add(key)
        if not opt.arguments:
            continue
        value, = opt.arguments
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        if x is None or key == "DIGITAL":
            continue
        if key in _COUNTS:
            if (not x.is_integer() or x < (0 if key == "REGRID_LIMIT" else 1)
                    or not integral_operand(value, lookup)):
                v.error(_INVALID, "Invalid integer count for " + key, value)
        elif key == "REGRID_MULTIPLIER":
            if x < 1 or x == 1 and not _multiplier_in_range(value):
                v.error(_INVALID, "REGRID_MULTIPLIER must be at least one", value)
        elif x <= 0:
            v.error(_INVALID, "Expected a positive value for " + key, value)


def finish(v, statements):
    references, models, subnodes, outputs, supported = set(), set(), set(), set(), set()
    requests = []
    for n, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(n, ast.Directive) or not n.arguments:
            continue
        words = tuple(n.keywords)
        if words == REFERENCE and certain:
            if level := coverage(references, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.duplicate_3dreference", "Repeated PEX 3DREFERENCE", n)
            references.add(region)
        elif words == COUPLING:
            requests.append((n, region, certain))
        elif words == pex_netlist.STACK:
            models.add(region)
            if any(opt.kind == "SUBNODE" for opt in n.arguments[1:]):
                subnodes.add(region)
        elif words == pex_netlist.NETLIST and certain and isinstance(n.arguments[0], ast.AstNode):
            # The optional legacy model precedes the output name and format.
            fmt = n.arguments[2 if isinstance(n.arguments[0], ast.GeometryOption) else 1]
            outputs.add(region)
            if fmt.kind in {"DSPF", "SPEF", "HSPICE"}:
                supported.add(region)

    # Models can follow their uses. SUBNODE is needed for output, not extraction alone.
    for n, region, certain in requests:
        level = coverage(models, region)
        if not level:
            (v.error if certain else v.warning)(
                "semantic.pex.coupling_companion", "PEX 3DIC COUPLING requires PEX NETLIST 3DIC", n)
        elif level == 1:
            v.warning("semantic.pex.conditional_companion", "The 3DIC model is conditional", n)
        elif conflict := coverage_excluding(outputs, supported, region):
            (v.error if certain and conflict == 2 else v.warning)(
                "semantic.pex.coupling_format", "TSV coupling requires DSPF, SPEF or HSPICE output", n)
        elif conflict := coverage_excluding(supported, subnodes, region):
            (v.error if certain and conflict == 2 else v.warning)(
                "semantic.pex.coupling_subnode", "TSV coupling output requires a SUBNODE", n)
