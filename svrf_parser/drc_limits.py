"""DRC cell, label and density limits independent of check-map result caps."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import head
from .numeric_expression import integral_operand
from .preprocessor_guards import compatible, configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup


CELL = ("DRC", "MAXIMUM", "CELL", "NAME", "LENGTH")
WARNINGS = ("DRC", "MAXIMUM", "UNATTACHED", "LABEL", "WARNINGS")
DENSITY = ("DRC", "MAXIMUM", "RESULTS", "DENSITY")
HEADS = {CELL, WARNINGS, DENSITY}
_KEYS = {"PRINT", "ALSO", "ALL", "ESTIMATE"}


def _reserved(p, i):
    return head(p, i, _KEYS) or directive_scalars.reserved(p, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    if p._field_definition(end - 1):
        p.pos = end - 1
        directive_scalars.issue(p, p.pos, "Incomplete DRC MAXIMUM directive")
    args = []
    density = tuple(words) == DENSITY
    i = directive_scalars.peek(p)
    if density and head(p, i, {"PRINT"}) and not directive_scalars.boundary(p, i, field=True):
        j = p._next_non_newline_index(i + 1)
        if directive_scalars.boundary(p, j, field=True):
            # PRINT belongs to this directive, not to the following prefix operation.
            t = p.tokens[i]
            raise ParseError("Expected ALSO after PRINT", t.line, t.col, t, recovery_end=j, recovery_limit=j)
        if not head(p, j, {"ALSO"}):
            directive_scalars.issue(p, j, "Expected ALSO after PRINT")
        p.pos = j + 1
        args.append(p._finish_node(ast.GeometryOption("PRINT ALSO", []), i))
        i = directive_scalars.peek(p)
    if not directive_scalars.boundary(p, i, field=True):
        if density and head(p, i, {"ALL"}):
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption("ALL", []), i))
        else:
            value = directive_scalars.read(p, i, " ".join(words), "a numeric limit", _reserved)
            # The expression parser also accepts bracketed formulas as groups.
            for j in range(i, p.pos):
                if p.tokens[j].raw == "[":
                    directive_scalars.issue(p, j, "Use parentheses in a numeric limit")
            args.append(value)
        i = directive_scalars.peek(p)
        if not directive_scalars.boundary(p, i):
            directive_scalars.issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            yield "scalar", field


def validate(v, node, scope):
    field = node.arguments[-1] if node.arguments else None
    if isinstance(field, ast.GeometryOption) and field.kind == "ALL":
        return
    if field is None or isinstance(field, ast.GeometryOption):
        v.error("semantic.directive.missing_argument", "Expected a maximum count", node)
        return
    v._validate_value(field, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    count = constant_number(field, lookup=lookup, on_error=v.error, require_finite=True)
    minimum = 1 if tuple(node.keywords) == CELL else 0
    if count is not None and (not count.is_integer() or count < minimum or not integral_operand(field, lookup)):
        v.error("semantic.directive.invalid_value", f"Expected an integer of at least {minimum}", field)


def _invalid_input(node):
    if not isinstance(node, ast.VariableDef):
        return True
    if node.environment:
        return False
    if len(node.values) != 1:
        return True
    value, = node.values
    return isinstance(value, ast.StringLiteral) or (
        isinstance(value, ast.NumberLiteral) and constant_number(value) is None)


def finish(v, statements):
    guards = v.symbol_table.guards
    seen, uses, inputs = set(), {}, {}
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        for _, field in fields(node):
            for ref in field.walk():
                if isinstance(ref, ast.LayerRef):
                    uses.setdefault(id(node), []).append(ref)
                    inputs.setdefault(ref.name.upper(), (set(), set()))
        if tuple(node.keywords) != CELL:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.results.duplicate", "Repeated cell name length limit", node)
        seen.add(region)

    # Unknown scalar values can be valid. Reject only references whose prior
    # declarations rule out a numeric value in every applicable branch.
    if not uses:
        return
    for node, region, certain in configuration_rows(statements, guards):
        if isinstance(node, (ast.VariableDef, ast.LayerDef, ast.LayerAssignment, ast.Group)):
            binding = inputs.get(node.name.upper())
            if binding is not None:
                invalid, possible = binding
                (invalid if certain and _invalid_input(node) else possible).add(region)
        for ref in uses.get(id(node), ()):
            invalid, possible = inputs[ref.name.upper()]
            if not any(compatible(r, region) for r in possible) and coverage(invalid, region) == 2:
                v.error("semantic.directive.invalid_value", "Expected one numeric limit value", ref)
