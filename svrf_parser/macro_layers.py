"""Bind layer-producing statement macros without changing the source tree."""

from collections import defaultdict
from dataclasses import dataclass, field

from . import ast
from .name_syntax import ascii_name_key as fold, layer_name_key, original_layer_key
from .preprocessor_guards import guaranteed


def _rows(body, guards, path=frozenset()):
    stack = [(iter(body), path)]
    while stack:
        stream, path = stack[-1]
        n = next(stream, None)
        if n is None:
            stack.pop()
            continue
        if isinstance(n, tuple):
            n = n[0]
        if isinstance(n, ast.IfDef):
            for yes, arm in ((False, n.else_body), (True, n.then_body)):
                child = path | {(id(n), yes)}
                if arm and guards.resolve(child) is not None:
                    stack.append((iter(arm), child))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)):
            stack.append((iter(n.body), path))
        elif isinstance(n, (ast.LayerAssignment, ast.MacroCall, ast.RuleCheckBlock)):
            yield n, path


@dataclass(eq=False)
class _Frame:
    definition: object
    parent: object
    bindings: dict
    private: set = field(default_factory=set)

    def argument(self, arg):
        if isinstance(arg, ast.LayerRef) and fold(arg.name) in self.bindings:
            return self.bindings[fold(arg.name)]
        return _argument(arg, self)

    def layer_key(self, value, quoted=False):
        key = layer_name_key(value)
        if key is None:
            return None
        owner, name = self, key[1]
        if not quoted and name in self.bindings:
            binding = self.bindings[name]
            if binding is None:
                return None
            owner, name, site = binding
            if name is None:
                return original_layer_key(site.value)
        return (owner, name) if owner and name in owner.private else layer_name_key(name)


def _argument(arg, owner):
    if isinstance(arg, ast.NumberLiteral) and type(arg.value) is int and 0 <= arg.value <= 1048575:
        return None, None, arg  # A numbered input cannot be an output name.
    if not isinstance(arg, (ast.LayerRef, ast.StringLiteral)):
        return None
    name = arg.name if isinstance(arg, ast.LayerRef) else arg.value
    if not name or name.startswith("$"):
        return None
    return owner, fold(name), None if isinstance(owner, _Frame) else arg


class MacroLayers:
    """One private namespace per invocation. Only actual output names escape."""

    def __init__(self):
        self.instances = defaultdict(list)
        self.exports = defaultdict(list)
        self.global_assignments = []
        self.assignment_only = set()
        self.limited = []
        self.caller_symbols = False

    def build(self, statements, table):
        if not table.macro_definitions:
            return
        bodies, parents, effects = {}, defaultdict(set), set()
        for key, definitions in table.macro_definitions.items():
            for path, macro in definitions:
                rows = list(_rows(macro.body, table.guards, path))
                bodies[macro] = rows
                params = {fold(p) for p in macro.params}
                for n, _ in rows:
                    if isinstance(n, ast.LayerAssignment) and fold(n.name) in params:
                        effects.add(key)
                    elif isinstance(n, ast.MacroCall):
                        parents[fold(n.name)].add(key)
        pending = list(effects)
        while pending:
            for caller in parents[pending.pop()] - effects:
                pending.append(caller)
                effects.add(caller)
        if not effects:
            return
        # Standalone macro fragments can rely entirely on inputs supplied by
        # the including deck. Exported outputs alone do not close that scope.
        self.caller_symbols = bool(table.layers or table.conditional_layers or table.variables
                                   or table.conditional_variables or table.rules or table.conditional_rules)
        roots = []
        for n, path in _rows(statements, table.guards):
            if isinstance(n, ast.MacroCall):
                roots.append((n, path, None))
            elif isinstance(n, ast.RuleCheckBlock):
                roots.extend((call, g, id(n)) for call, g in _rows(n.body, table.guards, path)
                             if isinstance(call, ast.MacroCall))
        # A helper called from a template may supply a private intermediate
        # referenced while validating that template, even before instantiation.
        for macro, rows in bodies.items():
            params = {fold(p) for p in macro.params}
            for n, path in rows:
                if isinstance(n, ast.MacroCall) and any(
                        isinstance(a, ast.StringLiteral) or
                        isinstance(a, ast.LayerRef) and fold(a.name) not in params for a in n.arguments):
                    roots.append((n, path, id(macro)))

        for call, path, owner in roots:
            pending = [(call, path, None)]
            budget = 65536
            complete = owner is None
            start = len(self.global_assignments)
            while pending:
                n, active, outer = pending.pop()
                key = fold(n.name)
                if key not in effects:
                    complete = False
                    continue
                if budget <= 0:
                    self.limited.append(call)
                    complete = False
                    break
                matches = 0
                for guard, macro in table.macro_definitions[key]:
                    params = [fold(p) for p in macro.params]
                    if (len(params) != len(n.arguments) or len(set(params)) != len(params)
                            or not table.paths_overlap(active, guard)):
                        continue
                    ancestor = outer
                    while ancestor and ancestor.definition is not macro:
                        ancestor = ancestor.parent
                    if ancestor:
                        complete = False
                        continue  # Macro recursion is diagnosed at its definition.
                    matches += 1
                    if complete and (not guaranteed(table.guards.resolve(guard), table.guards.resolve(active))
                                     or not all(isinstance(row, (ast.LayerAssignment, ast.MacroCall))
                                                for row in macro.body)):
                        complete = False
                    bindings = {p: outer.argument(a) if outer else _argument(a, owner)
                                for p, a in zip(params, n.arguments)}
                    frame = _Frame(macro, outer, bindings)
                    budget -= 1 + len(bodies[macro])
                    for stmt, branch in bodies[macro]:
                        context = active | branch
                        if table.guards.resolve(context) is None:
                            continue
                        if isinstance(stmt, ast.MacroCall):
                            pending.append((stmt, context, frame))
                        elif isinstance(stmt, ast.LayerAssignment) and stmt.expression is not None:
                            name = fold(stmt.name)
                            target = bindings.get(name, (frame, name, None))
                            if target is None or target[1] is None:
                                complete = False
                                continue
                            namespace, layer, site = target
                            instance = ast.LayerAssignment(layer, stmt.expression)
                            if isinstance(namespace, _Frame):
                                namespace.private.add(layer)
                            if site is not None:
                                instance.set_span(site.line, site.col, site.end_line, site.end_col,
                                                  site.start_offset, site.end_offset, site.source_text)
                                self.exports[namespace].append((instance, context))
                            self.instances[stmt].append((frame, instance, namespace, context))
                            if owner is None:
                                self.global_assignments.append((frame, instance, namespace, context))
                if matches != 1:
                    complete = False
            if complete and len(self.global_assignments) > start:
                self.assignment_only.add(call)

    def connect(self, graph, validator):
        if not self.instances:
            return
        table = validator.symbol_table
        reported = set()
        for instances in self.instances.values():
            for _, instance, namespace, path in instances:
                graph.definitions[namespace, instance.name].append((instance, path))
        # Only operands already classified as layer references are substituted.
        # This deliberately excludes matching scalar bounds and literal names.
        extra = []
        for stmt, (_, key), site, path in graph.references:
            for frame, instance, _, context in self.instances.get(stmt, ()):
                target = frame.bindings.get(key) if isinstance(site, ast.LayerRef) else None
                if target is not None:
                    namespace, name, origin = target
                    if name is None:
                        continue
                elif key in frame.bindings and isinstance(site, ast.LayerRef):
                    continue
                else:
                    namespace, name, origin = frame, key, None
                if isinstance(namespace, _Frame) and (namespace, name) not in graph.definitions:
                    namespace = None
                    origin = site
                active = context | path
                if table.guards.resolve(active) is not None:
                    extra.append((instance, (namespace, name), origin, active))
                    if origin in graph.actuals and origin not in reported:
                        scope, ready = graph.actuals[origin]
                        view = scope.child()
                        view.branch_path = active
                        quoted = isinstance(origin, ast.StringLiteral)
                        actual = origin.value if quoted else origin.name
                        before = len(validator.diagnostics)
                        if not ready and name in table.variables and not view.knows_layer_like(name):
                            validator.error("semantic.variable.before_definition",
                                            f"Variable {actual} is used before its VARIABLE declaration",
                                            origin, metadata={"symbol": actual})
                        else:
                            validator._warn_unknown_reference("semantic.reference.undefined", actual, origin,
                                                              view, context="layer", quoted=quoted)
                        if len(validator.diagnostics) != before:
                            reported.add(origin)
        graph.references.extend(extra)
