"""Comparison-side ownership of LVS declarations across conditional branches."""

from . import ast, lvs_devices, semantic_device_types, semantic_lvs_filter
from .name_syntax import ascii_name_key
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding

_ERRORS = {
    lvs_devices.TYPE: ("semantic.lvs_device.duplicate_type", "Repeated LVS DEVICE TYPE user type"),
    lvs_devices.MAP: ("semantic.lvs_device.duplicate_map", "Repeated LVS MAP DEVICE source selector"),
    lvs_devices.FILTER: ("semantic.lvs_filter.conflicting_shorts", "Conflicting LVS FILTER SHORT groups"),
}


def _text(name):
    if name is None:
        return ""
    return name.value if isinstance(name, ast.StringLiteral) else name.name


def _targets(command, args):
    if command == lvs_devices.TYPE:
        for arg in args[1:]:
            if not isinstance(arg, (ast.TraceName, ast.StringLiteral)):
                break
            yield arg, _text(arg), ""
    else:
        first = args[0]
        for item in first.arguments if isinstance(first, ast.GeometryOption) else [first]:
            yield item, _text(item.component_type), _text(item.component_subtype)


class ComparisonRules:
    def __init__(self, statements, guards):
        self.cases = {"NAMES": set(), "TYPES": set(), "SUBTYPES": set()}
        self.previous = {}
        for n, region, certain in configuration_rows(statements, guards):
            if (certain and isinstance(n, ast.Directive) and n.keywords[:3] == ["LVS", "COMPARE", "CASE"]
                    and "STRICT" not in n.keywords):
                fields = n.keywords[3:] or n.arguments
                for kind, regions in self.cases.items():
                    if "YES" in fields or kind in fields:
                        regions.add(region)

    def validate(self, v, node, scope):
        command = tuple(node.keywords)
        region = v.symbol_table.guards.resolve(scope.branch_path)
        if region is None:
            return
        names, types, subtypes = (coverage(self.cases[k], region) == 2 for k in ("NAMES", "TYPES", "SUBTYPES"))
        signature = None
        if command in (lvs_devices.TYPE, lvs_devices.MAP):
            semantic_device_types.validate(v, node, types=types, subtypes=subtypes)
        else:
            semantic_lvs_filter.validate(v, node, scope, names=names)
            if command == lvs_devices.UNUSED:
                return
            for arg in node.arguments:
                fields = arg.arguments if isinstance(arg, ast.GeometryOption) and arg.kind == "PROPERTY" else [arg]
                for field in fields:
                    if isinstance(field, ast.FilterProperty):
                        for bound in field.constraints:
                            if isinstance(bound.value, ast.LayerRef):
                                v._validate_value(bound.value, scope, context="scalar")
            signature = semantic_lvs_filter.short_signature(node, names=names)
            if signature is None:
                return

        sides = {a.kind for a in node.arguments if isinstance(a, ast.GeometryOption)
                 and a.kind in ("LAYOUT", "SOURCE")} or {"LAYOUT", "SOURCE"}
        for site, name, model in _targets(command, node.arguments):
            key = scope.lexical_owners, command, ascii_name_key(name), ascii_name_key(model)
            records = self.previous.setdefault(key, [])
            conflicts = {}
            for old, other, old_name, old_model, groups in records:
                if not sides.intersection(other) or command == lvs_devices.FILTER and groups == signature:
                    continue
                # A case-only collision disappears wherever the relevant comparison
                # mode is enabled. A later CASE statement also affects earlier rules.
                different_type = (bool(self.cases["TYPES"]) and name != old_name
                                  and key[2] not in semantic_device_types.BUILTIN_COMPONENTS)
                different_model = bool(self.cases["SUBTYPES"]) and model != old_model
                conflicts.setdefault((different_type, different_model), set()).add(old)
            level = 0
            for (different_type, different_model), owners in conflicts.items():
                excluded = self.cases["TYPES"] if different_type else set()
                if different_model:
                    excluded = excluded | self.cases["SUBTYPES"]
                level = max(level, coverage_excluding(owners, excluded, region))
            if level:
                code, msg = _ERRORS[command]
                (v.error if level == 2 else v.warning)(code, msg, site)
            records.append((region, sides, name, model, signature))
