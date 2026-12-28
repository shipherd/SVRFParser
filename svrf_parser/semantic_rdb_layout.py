"""File-wide contracts for GDS and OASIS results, without opening output files."""

from . import ast
from .dfm_defaults import RDB_FILE, RDB_NO_FILE
from .preprocessor_guards import compatible, coverage, guarded_fields, intersection


_HIERARCHY = {"USERMERGED", "PSEUDO", "USER", "COMBINE", "TOP"}
_MESSAGES = {
    "hierarchy": "Layout operations writing the same file must specify the same hierarchy option",
    "maximum": "Layout operations writing the same file must use the same maximum",
    "prefix": "Layout operations writing the same file must use the same prefix",
    "append": "Layout operations writing the same file must use the same suffix",
    "autoref": "AUTOREF prefixes differ for the same layout file",
    "metacell": "All operations writing the same layout file must agree on METACELL use",
    "subcell": "The same input layer cannot be written to different subcells of one file",
    "mapping": "Repeated layer number and datatype for the same input layer and subcell",
}
_UNKNOWN = object()


def _literal(value, scope):
    return _UNKNOWN if "$" in value or scope.knows_variable(value) else value


def _effective(history, query):
    """Subtract later assignments before considering older defaults for one field."""
    remaining = [query]
    for owner, value in reversed(history):
        pending, remaining = remaining, []
        for part in pending:
            if not compatible(owner, part):
                remaining.append(part)
                continue
            for test, side in owner.choices.items():
                other = part.arm(test, not side)
                if other is not None:
                    remaining.append(other)
                part = part.arm(test, side)
            yield value, part
        if not remaining:
            break
    for part in remaining:
        yield None, part


class LayoutOutputs:
    def __init__(self):
        self.settings = {}

    @staticmethod
    def update(validator, scope, args, changes):
        if scope.macro_owner is not None or args[0] != "RDB":
            return
        region = validator.symbol_table.guards.resolve(scope.branch_path)
        if region is None:
            return

        def assign(key, value):
            history = scope.rdb_defaults.get(key, ()) if region.parent is not None else ()
            scope.rdb_defaults[key] = (*history, (region, value))

        if args[1] not in ("GDS", "OASIS"):
            if changes:
                assign(("RDB", "FILE"), changes[-1][1])
            return
        fields = iter(args[2:])
        for key in fields:
            if key == "FILLONLY":
                continue
            value = "TOP" if key == "TOP" else next(fields)
            if not isinstance(value, str) or (key == "FILE" and value.upper().split(None, 1)[:1] == ["PIPE"]):
                value = _UNKNOWN
            else:
                value = _literal(value, scope) if key != "TOP" else value
            assign((args[1], key), value)

    @staticmethod
    def file_state(validator, scope, fmt):
        query = validator.symbol_table.guards.resolve(scope.branch_path)
        if query is None:
            return 0
        state = 0
        for value, _ in _effective(scope.rdb_defaults.get((fmt, "FILE"), ()), query):
            if value is None:
                state |= RDB_NO_FILE
            else:
                state |= value if fmt == "RDB" else RDB_FILE
        return state

    def _outputs(self, node, guards, region, scope):
        dest = node.modifiers[0]
        if isinstance(dest, ast.RdbLayoutChoice):
            headers = ((h.format, h.destination, r) for h, r in guarded_fields([dest.selector], guards, region))
        else:
            headers = [(node.op.split()[-1], dest, region)]
        for fmt, dest, part in headers:
            if dest.kind == "FILE":
                files = [(_literal(dest.value, scope), part)]
            elif dest.kind == "DEFAULT":
                files = _effective(scope.rdb_defaults.get((fmt, "FILE"), ()), part)
            else:
                continue
            for path, owner in files:
                if path and path is not _UNKNOWN:
                    yield fmt, path, owner

    def check(self, validator, scope, node):
        if scope.macro_owner is not None or not scope.in_rule:
            return
        guards = validator.symbol_table.guards
        query = guards.resolve(scope.branch_path)
        if query is None:
            return
        dest, *clauses = node.modifiers
        options = {c.keywords[0]: c for c in clauses}
        conflicts = {}

        def record(path, owner, kind, value, site, *, key=(), region=query):
            previous = self.settings.setdefault((path, kind, *key), {})
            for old, paths in previous.items():
                if kind != "mapping" and (value == old or (
                        value is not None and old is not None and _UNKNOWN in (value, old))):
                    continue
                for prior in paths:
                    overlap = intersection(owner, prior)
                    if overlap is not None:
                        conflicts.setdefault((kind, id(site)), (site, region, set()))[2].add(overlap)
            previous.setdefault(value, set()).add(owner)

        for fmt, path, owner in self._outputs(node, guards, query, scope):
            hierarchy = next((k for k in options if k in _HIERARCHY), "TOP")
            for name, key in (("hierarchy", hierarchy), ("prefix", "PREFIX"), ("append", "APPEND")):
                clause = options.get(key)
                if clause:
                    val = key if name == "hierarchy" else _literal(clause.arguments[0].value, scope)
                    record(path, owner, name, val, clause)
                else:
                    for val, part in _effective(scope.rdb_defaults.get((fmt, key), ()), owner):
                        record(path, part, name, val, dest)
            maximum = options.get("MAXIMUM")
            if not maximum or not maximum.arguments:
                record(path, owner, "maximum", "ALL", maximum or dest)
            elif isinstance(maximum.arguments[0], ast.NumberLiteral):
                record(path, owner, "maximum", maximum.arguments[0].value, maximum)
            if auto := options.get("AUTOREF"):
                prefix = _literal(auto.arguments[0].value, scope) if auto.arguments else "A"
                record(path, owner, "autoref", prefix, auto)
            meta = options.get("METACELL")
            record(path, owner, "metacell", bool(meta), meta or dest)
            if not meta:
                continue
            suffix = _literal(meta.arguments[0].value, scope)
            if suffix is _UNKNOWN:
                continue
            for row, region in guarded_fields(node.operands, guards, query):
                part = intersection(owner, region)
                if part is None or not isinstance(row.layer, (ast.LayerRef, ast.StringLiteral)):
                    continue
                layer = row.layer.name if isinstance(row.layer, ast.LayerRef) else row.layer.value
                if "$" in layer:
                    continue
                key = (layer.upper(),)
                record(path, part, "subcell", suffix, row, key=key, region=region)
                numbers = tuple(n.value if n else 0 for n in (row.number, row.datatype))
                record(path, part, "mapping", None, row, key=(*key, suffix, *numbers), region=region)

        for (kind, _), (site, region, paths) in conflicts.items():
            report = validator.error if coverage(paths, region) == 2 else validator.warning
            report("semantic.rdb.layout_" + kind, _MESSAGES[kind], site)
