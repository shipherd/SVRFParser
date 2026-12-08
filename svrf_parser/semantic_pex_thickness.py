"""Static checks only; the thickness equation is never evaluated."""

from collections import defaultdict

from . import ast
from .name_syntax import layer_name_key
from .preprocessor_guards import GuardIndex, coverage


def record_thickness(v, n, scope):
    v._validate_value(n.layer, scope, "layer")
    if n.kind == "NOMINAL":
        v._validate_value(n.value, scope, "scalar")
    else:
        calculation = False
        for row in n.body:
            for item in row.walk():
                if isinstance(item, ast.FuncCall) and item.name.upper() in {"WIDTH", "DENSITY"} and item.args:
                    v.error("semantic.pex.measurement_arity", "width() and density() take no arguments", item)
                calculation |= isinstance(item, (ast.EquationAssignment, ast.Include))
            calculation |= isinstance(row, (ast.Expression, ast.EquationName))
        if not calculation:
            v.error("semantic.pex.empty_equation", "Expected a thickness calculation", n)
    name = n.layer.name if isinstance(n.layer, ast.LayerRef) else n.layer.value
    if (key := layer_name_key(name)) is not None:
        v.thickness.append((n, key, scope.macro_owner, scope.branch_path))


def finish_thickness(v, statements):
    if not v.thickness:
        return
    guards = v.symbol_table.guards or GuardIndex(statements)
    donors, originals, derived = defaultdict(set), defaultdict(set), defaultdict(set)
    wanted = {key for _, key, _, _ in v.thickness}
    for node, key, owner, path in v.thickness:
        if node.kind == "EQN" and not node.ronly and (region := guards.resolve(path)) is not None:
            donors[key, owner].add(region)

    # Only index declarations for referenced layers, and only in decks with thickness settings.
    stack = [(iter(statements), None, guards.root)]
    while stack:
        stream, owner, region = stack[-1]
        n = next(stream, None)
        if n is None:
            stack.pop()
        elif isinstance(n, (ast.LayerDef, ast.LayerAssignment, ast.VariableDef, ast.Group)):
            if (key := layer_name_key(n.name)) in wanted:
                (originals if isinstance(n, ast.LayerDef) else derived)[key, owner].add(region)
        elif isinstance(n, ast.IfDef):
            for yes, arm in ((False, n.else_body), (True, n.then_body)):
                sub = guards.arm(region, id(n), yes)
                if arm and sub is not None:
                    stack.append((iter(arm), owner, sub))
        elif isinstance(n, (ast.DMacro, ast.EncryptedBlock, ast.TvfScript)):
            stack.append((iter(n.body), n if isinstance(n, ast.DMacro) else owner, region))
        elif isinstance(n, ast.IfExpr):
            for arm in (n.else_body, *(b for _, b in n.elseifs), n.then_body):
                stack.append((iter(arm), owner, region))
    for n, key, owner, path in v.thickness:
        query = guards.resolve(path)
        if query is None:
            continue
        def availability(index):
            return coverage(index.get((key, owner), set()) | index.get((key, None), set()), query)
        other = availability(derived)
        if other and not (owner and key[1] in owner.params):
            orig = availability(originals)
            if orig != 2:
                report = v.error if other == 2 and orig == 0 else v.warning
                report("semantic.pex.original_layer", "Thickness requires an original layer, not a derived value", n.layer)
        if n.ronly:
            status = availability(donors)
            if not status:
                (v.warning if owner else v.error)("semantic.pex.ronly_companion",
                         "RONLY needs a non-RONLY equation for this layer", n.ronly)
            elif status == 1:
                v.warning("semantic.pex.conditional_companion", "The non-RONLY equation exists on only some branches", n.ronly)
