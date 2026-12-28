"""Check layer origin requirements against visible, branch-specific definitions."""
from collections import defaultdict

from . import ast
from .name_syntax import ascii_name_key, layer_name_key, layer_operand_key
from .numeric_expression import valid_layer_literal
from .preprocessor_guards import GuardIndex, coverage, coverage_excluding
from .semantic_macros import guarded_cycle_sites
from .symbol_availability import Availability


def validate_definition(v, node, scope):
    if not node.name:
        v.error("semantic.layer.name", "Expected a nonempty original layer name", node)
    if not node.numbers:
        v.error("semantic.layer.missing_member", "An original layer needs at least one member", node)
    table = v.symbol_table
    for i, value in enumerate(node.numbers):
        if type(value) is int and 0 <= value <= 1048575:
            continue
        site = node.member_site(i)
        if not isinstance(value, str):
            v.error("semantic.layer.number", "Original layer ID must be an integer from 0 to 1048575", site)
            continue
        if "$" in value:
            continue
        choices = [(p, d) for p, d in table.original_definitions(ascii_name_key(value))
                   if table.paths_overlap(p, scope.branch_path)]
        status = table.cover((p for p, _ in choices), scope.branch_path)
        if status != Availability.DEFINITE:
            (v.warning if status == Availability.CONDITIONAL else v.error)(
                "semantic.layer.member", "Member does not resolve to an original layer on every active path", site)
        for path, dest in choices:
            v.layer_alias_edges.setdefault(node, []).append((dest, site, path | scope.branch_path))


def check_alias_cycles(v):
    seen = set()
    for _, site in guarded_cycle_sites(v.layer_alias_edges, v.symbol_table):
        if site not in seen:
            v.error("semantic.layer.cycle", "Circular original layer definition", site)
            seen.add(site)


def require_origin(v, layer, scope, invalid, code, message):
    if (key := layer_operand_key(layer)) and not key[0]:
        v.layer_origin_uses.append((layer, key, scope.lexical_owners, scope.branch_path, invalid, code, message))


def _derived(definition):
    return isinstance(definition, ast.LayerAssignment)


def require_original(v, layer, scope, code, message):
    if isinstance(layer, (ast.UnaryOp, ast.BinaryOp, ast.DRCOp, ast.ConstrainedExpr)):
        v.error(code, message, layer)
    else:
        require_origin(v, layer, scope, _derived, code, message)


def validate_original_operand(v, layer, scope, op, prefix):
    message = op+" requires an original input layer"
    literal = layer.operand if isinstance(layer, ast.UnaryOp) and layer.op == "+" else layer
    if isinstance(literal, ast.NumberLiteral):
        if not valid_layer_literal(literal):
            v.error(prefix+"layer_number", "Original layer number must be an integer from 0 to 1048575", layer)
    elif isinstance(layer, ast.FuncCall):
        v.error(prefix+"original_layer", message, layer)
    else:
        if op == "POLYGON" and isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
            name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
            if (scope.knows_variable(name) and scope.availability(("layers",), name)
                    in {Availability.ABSENT, Availability.UNAVAILABLE}):
                v.error(prefix+"original_layer", message, layer)
                return
        require_original(v, layer, scope, prefix+"original_layer", message)


def check_original_layers(v, statements):
    if not v.layer_origin_uses:
        return
    wanted = defaultdict(set)
    for _, key, _, _, invalid, _, _ in v.layer_origin_uses:
        wanted[key].add(invalid)
    guards = v.symbol_table.guards or GuardIndex(statements)
    records, rejected = defaultdict(lambda: (set(), set())), set()

    def record(name, owner, region, definition=None):
        key = layer_name_key(name)
        for invalid in wanted.get(key, ()):
            bad = invalid(definition)
            records[key,owner,invalid][bad].add(region)
            if bad:
                rejected.add((key, invalid))

    for owner, exports in v.symbol_table.macro_layers.exports.items():
        for instance, path in exports:
            record(instance.name, owner, guards.resolve(path), instance)
    stack = [(iter(statements), None, guards.root)]
    while stack:
        items, owner, region = stack[-1]
        n = next(items,None)
        if n is None:
            stack.pop()
        elif isinstance(n,(ast.LayerDef,ast.LayerAssignment,ast.VariableDef,ast.Group)):
            record(n.name,owner,region,n)
        elif isinstance(n,ast.IfDef):
            for yes, arm in ((False,n.else_body), (True,n.then_body)):
                r = guards.arm(region,id(n),yes)
                if arm and r is not None:
                    stack.append((iter(arm),owner,r))
        elif isinstance(n,(ast.RuleCheckBlock,ast.DMacro,ast.PropertyBlock)):
            for name in n.params if isinstance(n,ast.DMacro) else n.properties if isinstance(n,ast.PropertyBlock) else ():
                record(name,id(n),region)
            stack.append((iter(n.body),id(n),region))
        elif isinstance(n,(ast.EncryptedBlock,ast.TvfScript)):
            stack.append((iter(n.body),owner,region))
        elif isinstance(n,ast.Directive) and n.property_block:
            stack.append((iter((n.property_block,)),owner,region))
        elif isinstance(n,ast.IfExpr):
            for arm in (n.else_body, *(body for _,body in n.elseifs), n.then_body):
                stack.append((iter(arm),owner,region))

    def classification(key, owners, region, invalid):
        hidden, other, bad = set(), False, False
        for owner in (*reversed(owners), None):
            local = records.get((key,owner,invalid))
            if not local:
                continue
            accepted, mismatches = local
            other |= bool(coverage_excluding(accepted,hidden,region))
            bad |= bool(coverage_excluding(mismatches,hidden,region))
            hidden.update(accepted,mismatches)
            if coverage(hidden,region)==2:
                break
        if not bad:
            return 0
        return 1 if other or coverage(hidden,region)!=2 else 2

    cache = {}
    for site, key, owners, path, invalid, code, message in v.layer_origin_uses:
        if (key, invalid) not in rejected or (region := guards.resolve(path)) is None:
            continue
        query = key,owners,region,invalid
        if query not in cache:
            cache[query] = classification(*query)
        level = cache[query]
        if level:
            report = v.error if level==2 else v.warning
            report(code, message, site)
