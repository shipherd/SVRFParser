"""Soft-connection reporting and the per-check result limit."""

from . import ast, lvs_limits
from .measurement_fields import head
from .name_syntax import NAME_PART_TYPES, layer_operand_key, original_layer_key
from .numeric_expression import integral_operand, literal_decimal, valid_layer_literal
from .offgrid import layer_type
from .layer_fields import boundary, issue, signed_operand
from .pex_net_selectors import _boundary, _name_end
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .semantic_connect_layers import ConnectivityLayers
from .semantic_connectivity import _usable
from .semantic_directive_contracts import LVS_SOFTCHK_CONTRACT
from .semantic_original_layers import validate_original_operand


SOFTCHK = ("LVS", "SOFTCHK")
MAXIMUM = (*SOFTCHK, "MAXIMUM", "RESULTS")
HEADS = {SOFTCHK, MAXIMUM}
_FLAGS = LVS_SOFTCHK_CONTRACT.value_sets["third_arg_values"]
_SELECTORS = LVS_SOFTCHK_CONTRACT.value_sets["second_arg_values"] - _FLAGS
_PREFIX = "semantic.lvs_softchk."


def parse(p, words, end) -> ast.Directive:
    if tuple(words) == MAXIMUM:
        # The scalar scanner permits whitespace in names. Do not let a trailing
        # qualifier claim the first word of the next statement.
        i = p._next_non_newline_index(end)
        if p.tokens[i].type in NAME_PART_TYPES:
            stop = _name_end(p, i)
            if p.tokens[stop].raw in {":", "::"}:
                issue(p, stop, "Incomplete qualified name")
        return lvs_limits.parse(p, words, end)
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if not boundary(p, i):
        args.append(signed_operand(p, i))
        for choices in (_SELECTORS, _FLAGS):
            i = p._next_non_newline_index()
            if head(p, i, choices) and not boundary(p, i):
                p.pos = i + 1
                args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            issue(p, i, "Unexpected field in LVS SOFTCHK")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    role = "layer" if tuple(node.keywords) == SOFTCHK else "scalar"
    for arg in node.arguments:
        yield ("literal" if isinstance(arg, ast.GeometryOption) else role), arg


def _above_maximum(site, x):
    # Only the rounded endpoint needs a second comparison. The evaluator
    # already accounted for signs, including a minus folded into the literal.
    if x != 2**64:
        return x > 2**64
    magnitude = literal_decimal(site)
    return magnitude is not None and magnitude > 2**64


def _limit(v, site, scope):
    if isinstance(site, ast.GeometryOption):
        return
    v._validate_value(site, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    x = constant_number(site, lookup=lookup, on_error=v.error, require_finite=True)
    if x is not None and (x < 1 or not x.is_integer() or not integral_operand(site, lookup)
                          or _above_maximum(site, x)):
        v.error("semantic.directive.invalid_value", "Expected an integer from 1 to 2^64", site)


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + " ".join(node.keywords), node)
        return
    layer = node.arguments[0]
    if tuple(node.keywords) == MAXIMUM:
        _limit(v, layer, scope)
    elif isinstance(layer, ast.NumberLiteral):
        validate_original_operand(v, layer, scope, "LVS SOFTCHK", _PREFIX)
    else:
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error(_PREFIX + "name", "Expected a nonempty layer name", layer)
            return
        v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
        if layer_type(v, scope, layer) in {"edge", "error", "invalid"}:
            v.error(_PREFIX + "polygon", "LVS SOFTCHK requires a polygon layer", layer)


def _key(layer):
    if not isinstance(layer, ast.NumberLiteral):
        return layer_operand_key(layer)
    if valid_layer_literal(layer):
        return original_layer_key(int(layer.value))
    return None


def finish(v, statements):
    guards = v.symbol_table.guards
    seen, uses = set(), []
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if words == MAXIMUM:
            level = coverage(seen, region)
            if level:
                report = v.error if level == 2 else v.warning
                report(_PREFIX + "duplicate_maximum", "Repeated LVS SOFTCHK MAXIMUM RESULTS", node)
            seen.add(region)
        elif words == SOFTCHK and (key := _key(node.arguments[0])) is not None:
            uses.append((node.arguments[0], key, region))
    if not uses:
        return

    layers = ConnectivityLayers(guards.root)
    opaque, soft = set(), []
    for node, region, certain in configuration_rows(statements, guards):
        if not certain or isinstance(node, (ast.Include, ast.MacroCall, ast.EncryptedBlock, ast.TvfScript, ast.ErrorNode)):
            opaque.add(region)
        elif isinstance(node, ast.LayerDef):
            layers.alias(node, region)
        elif isinstance(node, ast.LayerAssignment):
            layers.copies.assignment(node, region)
        elif isinstance(node, ast.Connect) and node.soft:
            if _usable(node):
                soft.append((node, region))
            else:
                opaque.add(region)
    layers.prepare(opaque)
    # With no hard rows, only SCONNECT lower inputs can supply an upper layer.
    for node, region in soft:
        layers.inputs(node, region)
    for layer, key, region in uses:
        level = layers.status(layers.find(key), region, upper=True)
        if not level:
            v.error(_PREFIX + "not_lower", "Expected an SCONNECT lower layer", layer)
        elif level == 1:
            v.warning(_PREFIX + "conditional", "Not an SCONNECT lower layer on every branch", layer)
