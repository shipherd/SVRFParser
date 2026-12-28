"""Derived layer cycles and connectivity-dependent extraction inputs (SVRF EXT4)."""

from collections import defaultdict

from . import ast
from .name_syntax import ascii_name_key, connect_layer_key, layer_name_key
from .operation_schema import CONNECTIVITY_DEPENDENCY, OPERATION_SCHEMA_REGISTRY
from .preprocessor_guards import compatible, coverage, coverage_excluding, guaranteed, split_query
from .semantic_macros import guarded_cycle_sites


class AssignmentCycles:
    """Collect typed operands during validation and resolve forward edges afterwards."""

    def __init__(self):
        self.definitions = defaultdict(list)
        self.references = []
        self.current = None
        self.actuals = {}
        self.rule_owners = set()

    def call(self, node, scope):
        if scope.macro_owner or not scope.symbol_table.macro_layers.caller_symbols:
            return
        for arg in node.arguments:
            if isinstance(arg, (ast.LayerRef, ast.StringLiteral)):
                name = arg.name if isinstance(arg, ast.LayerRef) else arg.value
                self.actuals[arg] = scope, scope.knows_variable(name)

    def validate(self, validator, node, scope):
        enclosing = self.current
        self.current = None
        if not scope.in_property:
            owner = scope.lexical_owners[-1] if scope.lexical_owners else None
            self.definitions[owner, ascii_name_key(node.name)].append((node, scope.branch_path))
            self.current = node, owner
        try:
            validator._validate_value(node.expression, scope)
        finally:
            self.current = enclosing

    def reference(self, name, site, scope):
        node, owner = self.current
        if owner == (scope.lexical_owners[-1] if scope.lexical_owners else None):
            self.references.append((node, (owner, ascii_name_key(name)), site, scope.branch_path))

    def finish(self, validator):
        # A dependency leaving its lexical scope cannot return to a local name.
        table = validator.symbol_table
        table.macro_layers.connect(self, validator)
        for (owner, name), declarations in self.definitions.items():
            if len(declarations) < 2 or owner not in self.rule_owners:
                continue
            earlier = []
            for node, path in sorted(declarations, key=lambda item: item[0].start_offset or 0):
                if any(table.paths_overlap(path, other) for other in earlier):
                    validator.error("semantic.duplicate_layer", f"Duplicate layer definition for {name}", node)
                earlier.append(path)
        for call in table.macro_layers.limited:
            validator.warning("semantic.macro.layer_limit", "Macro layer expansion limit reached", call)
        edges = {}
        for node, key, site, path in self.references:
            for target, guard in self.definitions.get(key, ()):
                if not path or not guard or table.paths_overlap(path, guard):
                    edges.setdefault(node, []).append((target, site, path | guard))
        sites = {site for _, site in guarded_cycle_sites(edges, table) if site is not None}
        for site in sorted(sites, key=lambda n: (n.start_offset or 0, n.end_offset or 0)):
            validator.error("semantic.assignment.cycle", "Circular derived layer definition", site)


_DIRECT = object()


def _effects(expr, device, region, guards, choices, frame):
    """Read geometry arguments only. Scalar limits, text and net names are not layers."""
    refs, pending = {}, list(expr) if isinstance(expr, list) else [expr]

    def reference(value, quoted=False):
        key = frame.layer_key(value, quoted) if frame else layer_name_key(value)
        if key is not None:
            refs[key] = None

    while pending:
        n = pending.pop()
        if isinstance(n, (ast.VoltageLayer, ast.EdgeDirectedLayer, ast.SizeRestriction)):
            pending.append(n.layer)
            continue
        if isinstance(n, ast.IfDef):
            # Treat an embedded choice like an unnamed layer with guarded
            # definitions, so the same path must reach both clause and use.
            key = object()
            choices[key] = [(arm, body, frame) for yes, body in ((True, n.then_body), (False, n.else_body))
                            if body and (arm := guards.arm(region, id(n), yes)) is not None]
            refs[key] = None
            continue
        if isinstance(n, ast.VoltageParameters):
            pending.append(n.net_layer)
            continue
        if isinstance(n, ast.VoltageOption):
            if n.kind in {"OVERRIDE", "INVALID", "SELECTED"} or n.kind.startswith("EXCLUDE SHIELDED BY"):
                pending.extend(n.arguments)
            continue
        if isinstance(n, (ast.LayerRef, ast.StringLiteral)):
            reference(n.name if isinstance(n, ast.LayerRef) else n.value, isinstance(n, ast.StringLiteral))
            continue
        if isinstance(n, ast.ConstrainedExpr):
            op = getattr(n.expr, "op", "")
            cs, ms = n.constraints, n.modifiers
            pending.append(n.expr)
        elif isinstance(n, ast.DRCOp):
            op, cs, ms = n.op, n.constraints, n.modifiers
            count = len(n.operands)
            pending.extend(arg for i, arg in enumerate(n.operands)
                           if OPERATION_SCHEMA_REGISTRY.operand_role(op, i, count) in (None, "layer"))
            if op.startswith("DFM DV"):
                pending.extend(ms)
            elif op == "SIZE":
                pending.extend(m for m in ms if isinstance(m, ast.SizeRestriction))
        elif isinstance(n, ast.BinaryOp) and n.op[:1].isalpha():
            op, cs, ms = n.op, (), ()
            pending.extend((n.left, n.right))
        elif isinstance(n, ast.UnaryOp) and n.op[:1].isalpha():
            op, cs, ms = n.op, (), ()
            pending.append(n.operand)
        else:
            continue
        if device and op == "DEVICE LAYER":
            return _DIRECT
        kind = CONNECTIVITY_DEPENDENCY.get(op)
        if not device and kind == "always":
            return _DIRECT
        if kind == "critical_area":
            flags = {m.kind for m in ms if isinstance(m, ast.GeometryOption)}
            if not device and "SHORT" in flags and "POLYGONAL" not in flags:
                return _DIRECT
            for m in ms:
                if isinstance(m, ast.GeometryOption) and m.kind in {"OPENVIA", "EXCLUDE EDGE"}:
                    pending.extend(m.arguments)
        if device:
            kind = None
        i = 0
        while i < len(ms):
            m = ms[i]
            if kind == "filter" and isinstance(m, ast.GeometryOption) and m.kind in {"CONNECTED", "NOT CONNECTED"}:
                return _DIRECT
            if isinstance(m, ast.GeometryOption) and m.kind in {"INSIDE OF LAYER", "LOCATE", "BLOCKOUT"}:
                pending.extend(m.arguments[:1])
            elif isinstance(m, ast.GeometryOption) and m.kind == "ANCHOR_EDGES":
                pending.extend(m.arguments[:2])
            elif isinstance(m, ast.GeometryOption) and m.kind == "BLOCK":
                pending.extend(m.arguments[1:2])
            if (kind == "by_net" and cs and isinstance(m, tuple) and m[0] == "BY"
                    and isinstance(m[1], ast.LayerRef) and m[1].name == "NET"):
                return _DIRECT
            if (m == "INSIDE" and all(type(w) is str for w in ms[i:i+3])
                    and list(ms[i:i+3]) == ["INSIDE", "OF", "LAYER"] and i+3 < len(ms)):
                i += 3
                if isinstance(ms[i], str):
                    parts = [ms[i]]
                    while i+2 < len(ms) and ms[i+1] in (":", "::") and isinstance(ms[i+2], str):
                        parts.extend(ms[i+1:i+3])
                        i += 2
                    reference("".join(parts))
            elif kind == "filter" and type(m) is str and m in {"CONNECTED", "NOT CONNECTED"}:
                return _DIRECT
            i += 1
    return frozenset(refs)


def _undecided(owners, query):
    return next((r for r in owners if compatible(r, query) and not guaranteed(r, query)), None)


class Derivations:
    def __init__(self, root, *, device=False):
        self.root = root
        self.device = device
        self.defs = defaultdict(list)
        self.uses = []

    def define(self, node, region):
        key = layer_name_key(node.name)
        if key is not None:
            self.defs[key].append((region, getattr(node, "expression", None), None))

    def project(self, macros, guards):
        # Keep private temporaries out of the caller's name table. A helper
        # may write into the enclosing invocation rather than its own frame.
        for frame, instance, owner, path in macros.global_assignments:
            key = (owner, instance.name) if owner else layer_name_key(instance.name)
            if key is not None:
                self.defs[key].append((guards.resolve(path), instance.expression, frame))

    def _prepare(self, roots, guards):
        # Reverse reachability first: benign cycles and unrelated branch choices
        # need not participate in any guarded query.
        compiled, users, direct, choices = {}, defaultdict(set), set(), {}
        pending = list(roots)
        while pending:
            key = pending.pop()
            if key in compiled:
                continue
            defs = compiled[key] = []
            for region, expr, frame in self.defs.get(key, choices.get(key, ())):
                effect = _effects(expr, self.device, region, guards, choices, frame)
                defs.append((region, effect))
                if effect is _DIRECT:
                    direct.add(key)
                else:
                    for ref in effect:
                        users[ref].add(key)
                        if ref not in compiled and (ref in self.defs or ref in choices):
                            pending.append(ref)

        def flood(seeds, edges):
            seen, work = set(seeds), list(seeds)
            while work:
                for node in edges.get(work.pop(), ()):
                    if node not in seen:
                        seen.add(node)
                        work.append(node)
            return seen

        may = flood(direct, users)
        self.groups, stable, direct = {}, defaultdict(set), set()
        for key in may:
            groups = self.groups[key] = defaultdict(list)
            for r, effect in compiled[key]:
                groups[_DIRECT if effect is _DIRECT else effect & may].append(r)
            if len(groups) == 1:
                effect, owners = next(iter(groups.items()))
                if coverage(owners, self.root) == 2:
                    if effect is _DIRECT:
                        direct.add(key)
                    else:
                        for ref in effect:
                            stable[ref].add(key)
        self.always = flood(direct, stable)

    def _trace(self, name, region):
        pending, seen, pivot = [name], set(), None
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            if key in self.always:
                return True, None
            active = [(effect, owners, state) for effect, owners in self.groups[key].items()
                      if (state := coverage(owners, region))]
            if len(active) == 1 and active[0][2] == 2:
                effect = active[0][0]
                if effect is _DIRECT:
                    return True, None
                pending.extend(effect)
            elif pivot is None and any(effect for effect, _, _ in active):
                for _, owners, state in active:
                    if state == 1:
                        pivot = _undecided(owners, region)
                        if pivot is not None:
                            break
        return False, pivot

    def report(self, validator, mode, opaque, closed):
        inputs, attaches = [], []
        for n, r in self.uses:
            if isinstance(n, ast.Device):
                for site in n._recognition_sites:
                    key = layer_name_key(site.name)
                    if key in self.defs:
                        inputs.append((site, key, r))
                continue
            if isinstance(n, ast.Attach):
                site = n.layer_site(0)
                key = connect_layer_key(n.layer, site)
                if key in self.defs:
                    attaches.append((site, key, r))
                continue
            args = [(value, n.layer_site(i)) for i, value in enumerate(n.layers)]
            if n.via_layer is not None:
                args.append((n.via_layer, n.via_site()))
            for value, site in args:
                key = connect_layer_key(value, site)
                if key in self.defs:
                    inputs.append((site, key, r))
        for site, key, r in attaches:
            defs = self.defs[key]
            state = coverage_excluding([g for g, expr, _ in defs if expr is not None],
                                       [g for g, expr, _ in defs if expr is None], r)
            if state == 2:
                validator.error("semantic.attach.derived_source", "ATTACH source must be an original layer", site)
            elif state:
                validator.warning("semantic.attach.conditional_derived_source",
                                  "ATTACH source is derived on some branches", site)
        if not inputs:
            return
        self._prepare({key for _, key, _ in inputs}, validator.symbol_table.guards)
        cache = {}
        for site, key, r in inputs:
            if key not in self.groups:
                continue
            if (key, r) not in cache:
                cache[key, r] = self._status(key, r, mode, opaque, closed, [128], 0)
            state = cache[key, r]
            if self.device:
                if state:
                    (validator.error if state == 2 else validator.warning)(
                        "semantic.device_layer.extraction_input",
                        "Device seed output cannot feed CONNECT, SCONNECT or device recognition", site)
                continue
            if state == 2:
                validator.error("semantic.connect.dependent_layer",
                                "Extraction input depends on connectivity without applicable incremental DRC", site)
            elif state:
                validator.warning("semantic.connect.conditional_dependent_layer",
                                  "Extraction input may depend on connectivity without applicable incremental DRC", site)

    def _status(self, key, region, mode, opaque, closed, budget, depth):
        enabled, outside, uncertain = 0, 2, 0
        if not self.device:
            enabled, outside = coverage(mode.enabled, region), coverage(mode.outside, region)
            uncertain = coverage(mode.uncertain, region)
        if enabled == 2 and not (outside or uncertain):
            return 0
        proved, pivot = self._trace(key, region)
        if proved:
            if outside == 2:
                return 2
            if not enabled:
                unknown = coverage(mode.unknown, region)
                return 1 if unknown or not closed or coverage(opaque, region) else 2
            for owners, state in ((mode.enabled, enabled), (mode.outside, outside), (mode.uncertain, uncertain)):
                if state == 1:
                    pivot = _undecided(owners, region)
                    if pivot is not None:
                        break
            if pivot is None:
                return 1
        if pivot is None:
            return 0
        if depth >= 32 or not budget[0]:
            return int(proved)  # Never turn an unexplored branch into a definite violation.
        budget[0] -= 1
        a, b = split_query(region, pivot)
        x = self._status(key, a, mode, opaque, closed, budget, depth+1)
        y = self._status(key, b, mode, opaque, closed, budget, depth+1)
        return x if x == y else 1
