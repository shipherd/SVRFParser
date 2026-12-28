"""Default and original-layer layout grids, independent of PRECISION."""

from . import ast, directive_scalars, layer_fields
from .dfm_lefdef_limit import _positive_integer
from .name_syntax import ascii_name_key
from .numeric_expression import integral_operand
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .semantic_original_layers import require_original


DEFAULT = ("RESOLUTION",)
LAYERS = ("LAYER", "RESOLUTION")
HEADS = {DEFAULT, LAYERS}


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    minimum = 2 if tuple(words) == LAYERS else 1
    while not layer_fields.boundary(p, i := p._next_non_newline_index()):
        # A postfix operation owns its input, but a prefix operation can follow a second step.
        if len(args) >= minimum and p.tokens[i].value != "MASK" and directive_scalars.boundary(p, i, field=True):
            break
        args.append(layer_fields.signed_operand(p, i, "Expected a grid step"))
    return ast.Directive(words, args, **p._loc(start))


def _split(args, variable):
    # Only trailing variables can supply a step. Quoted digits are layer names.
    i = len(args)
    while i:
        arg = args[i-1]
        if not (isinstance(arg, ast.NumberLiteral) or isinstance(arg, ast.LayerRef) and variable(arg.name)):
            break
        i -= 1
    return i


def fields(node, variable_names=()):
    start = 0
    if tuple(node.keywords) == LAYERS:
        # A second-last name can be a step only if a variable supplies it.
        start = _split(node.arguments, lambda name: name.upper() in variable_names)
    for i, arg in enumerate(node.arguments):
        yield ("layer" if i < start else "scalar"), arg


def _name(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    args = node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected a grid step", node)
        return
    first = 0
    if tuple(node.keywords) == LAYERS:
        first = _split(args, scope.knows_variable)
        if not first or len(args)-first not in (1, 2) or any(isinstance(x, ast.NumberLiteral) for x in args[:first]):
            v.error("semantic.directive.argument_shape", "Expected layer names and one or two grid steps", node)
            return
        for layer in args[:first]:
            name = _name(layer)
            if not name:
                v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
                continue
            v._warn_unknown_layer("semantic.layer_resolution.unknown_layer", name, layer, scope, named=True)
            require_original(v, layer, scope, "semantic.layer_resolution.original_layer",
                             "LAYER RESOLUTION requires an original input layer")
    elif len(args) > 2:
        v.error("semantic.directive.invalid_value", "Expected one or two grid steps", args[2])
        return
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for step in args[first:]:
        if not isinstance(step, ast.StringLiteral):
            v._validate_value(step, scope, context="scalar")
            if isinstance(step, ast.NumberLiteral):
                if _positive_integer(step):
                    continue
            else:
                x = constant_number(step, lookup=lookup, on_error=v.error)
                if x is None or x > 0 and x % 1 == 0 and integral_operand(step, lookup):
                    continue
        v.error("semantic.directive.invalid_value", "Expected a positive integer grid step", step)


def finish(v, statements):
    seen, variables = {}, {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain:
            continue
        if isinstance(node, ast.VariableDef):
            variables.setdefault(ascii_name_key(node.name), set()).add(region)
            continue
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words == DEFAULT:
            sites = (node,)
        elif words == LAYERS:
            first = _split(node.arguments, lambda name: coverage(variables.get(ascii_name_key(name), ()), region))
            if len(node.arguments)-first not in (1, 2):
                continue
            sites = node.arguments[:first]
        else:
            continue
        for site in sites:
            if isinstance(site, ast.NumberLiteral):
                continue
            key = None if site is node else ascii_name_key(_name(site))
            owners = seen.setdefault(key, set())
            level = coverage(owners, region)
            if level:
                (v.error if level == 2 else v.warning)(
                    "semantic.resolution.duplicate", "Repeated grid specification", site)
            owners.add(region)
