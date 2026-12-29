"""Static macro signatures and branch-compatible recursion checks."""

from collections import defaultdict

from . import ast
from .symbol_availability import Availability


def direct_macro(table, call):
    """Only a single unconditional CMACRO signature permits direct binding."""
    if not isinstance(call, ast.MacroCall) or call.kind != "CMACRO":
        return None
    definitions = table.macro_definitions.get(call.name.upper(), ())
    if len(definitions) != 1:
        return None
    guard, macro = definitions[0]
    if not guard and len(macro.params) == len(call.arguments):
        return macro
    return None


def distinct_params(macro):
    return len(set(macro.params)) == len(macro.params)


def enable_fmacro(validator, node, path):
    if any(validator.symbol_table.paths_overlap(path, other) for other in validator.fmacro_enable_paths):
        validator.error("semantic.preprocessor.duplicate_using", "#USING KEYWORD FMACRO may only appear once", node)
    validator.fmacro_enable_paths.append(path)


def check_fmacro_enablement(validator):
    for node, path in validator.fmacro_calls:
        if validator.symbol_table.cover(validator.fmacro_enable_paths, path) != Availability.DEFINITE:
            validator.warning("semantic.macro.fmacro_not_enabled", "FMACRO requires #USING KEYWORD FMACRO", node)


def check_macro_call(validator, name, node, scope, device):
    table = validator.symbol_table
    choices = [(guard, macro) for guard, macro in table.macro_definitions.get(name.upper(), ())
               if table.paths_overlap(guard, scope.branch_path)]
    if not choices:
        return
    count = len(node.cmacro_args if device else node.arguments)
    counts = {len(macro.params) for _, macro in choices}
    # A DEVICE call is embedded in a larger statement. Trailing layer operands
    # may belong to the DEVICE after textual substitution, not to the macro.
    if count not in counts and (not device or count < min(counts)):
        expected = " or ".join(str(n) for n in sorted(counts))
        validator.error("semantic.macro.argument_count", f"{name} expects {expected} argument(s), got {count}", node,
                        metadata={"expected_counts": sorted(counts), "actual_count": count})
    elif not device and len(counts) > 1 and count in counts:
        validator.warning("semantic.macro.conditional_argument_count",
                          f"The {count} supplied argument(s) do not fit every reachable definition of {name}", node)
    if scope.macro_owner is not None:
        edges = validator.macro_calls.setdefault(scope.macro_owner, [])
        edges.extend((macro, node, guard | scope.branch_path) for guard, macro in choices)


def _components(edges):
    """Iterative Kosaraju traversal, including long chains feeding a small cycle."""
    reverse = defaultdict(list)
    order, seen = [], set()
    for root in edges:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(edges[root]))]
        while stack:
            node, outgoing = stack[-1]
            edge = next(outgoing, None)
            if edge is None:
                order.append(node)
                stack.pop()
                continue
            target = edge[0]
            if target not in edges:
                continue
            reverse[target].append(node)
            if target not in seen:
                seen.add(target)
                stack.append((target, iter(edges[target])))
    component = {}
    for root in reversed(order):
        if root in component:
            continue
        component[root] = root
        pending = [root]
        while pending:
            for node in reverse.get(pending.pop(), ()):
                if node not in component:
                    component[node] = root
                    pending.append(node)
    return component


def guarded_cycle_sites(edges, table):
    """Yield references that can return to their owner on one reachable branch."""
    if not edges:
        return
    component = _components(edges)
    # A single reachable path covering every internal edge proves the whole
    # component at once. Otherwise check each reference on its own path.
    witness = {}
    for src, calls in edges.items():
        group = component[src]
        common = witness.get(group, frozenset())
        if common is None:
            continue
        for dst, _, path in calls:
            if component.get(dst) is group and not path <= common:
                common = path if common <= path else None
                if common is None:
                    break
        witness[group] = common
    for owner in edges:
        group = component[owner]
        for dest, call, conditions in edges[owner]:
            if component.get(dest) is not group:
                continue
            if witness[group] is not None:
                yield owner, call
                continue
            pending = [(dest, conditions)]
            seen = set()
            while pending:
                current, path = pending.pop()
                if current is owner:
                    yield owner, call
                    break
                if (current, path) in seen:
                    continue
                seen.add((current, path))
                pending.extend((target, path | guard) for target, _, guard in edges[current]
                               if component.get(target) is group and table.paths_overlap(guard, path))


def check_macro_cycles(validator):
    for owner, call in guarded_cycle_sites(validator.macro_calls, validator.symbol_table):
        validator.error("semantic.macro.recursive", f"Recursive expansion of DMACRO {owner.name}", call)
