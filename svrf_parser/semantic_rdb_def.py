"""Static DEF backannotation checks. Do not inspect input or output layout files."""

from . import ast
from .numeric_expression import integral_operand
from .rdb_def import def_fields
from .scalar_values import scoped_lookup
from .symbol_availability import Availability, guarded_availability


_PRECISIONS = {100, 200, 400, 800, 1000, 2000, 4000, 8000, 10000, 20000}
_BAD_PREFIX = frozenset('-[]/#*%\\",')
_REPEAT = {"COMPONENTS", "ARRAYVIASPACING", "VIASTACK"}
_ALIAS = {"NETMODE": "NEWNETMODE", "INCOMPLETEVIAMODE": "VIAAUTOFIX"}


def _layer(value):
    return (value.name if isinstance(value, ast.LayerRef) else value.value).upper()


def _record(validator, scope, key, setting, where, code, message):
    """None means exclusive use. Otherwise identical settings are compatible."""
    if scope.macro_owner is not None or not scope.in_rule:
        return
    previous = validator.def_settings.setdefault(key, {})
    status = guarded_availability((p for v, paths in previous.items() if setting is None or v != setting
                                   for p in paths), scope.branch_path)
    if status == Availability.DEFINITE:
        validator.error(code, message, where)
    elif status == Availability.CONDITIONAL:
        validator.warning(code, message, where)
    previous.setdefault(setting, set()).add(scope.branch_path)


def validate_def(validator, op, scope):
    dest, *clauses = op.modifiers
    def err(code, text, where):
        validator.error("semantic.rdb.def_" + code, text, where)

    inputs = {}
    for layer in op.operands:
        inputs.setdefault(_layer(layer), layer)
        validator._validate_value(layer, scope, context="layer")
    static_file = "$" not in dest.value and not scope.knows_variable(dest.value)
    if static_file:
        for name, layer in inputs.items():
            _record(validator, scope, ("input", dest.value, name), None, layer, "semantic.rdb.def_shared_input",
                    "An earlier DEF operation uses this input layer for the same file")

    options, mapped, mapped_inputs, components, spacing = {}, set(), set(), set(), set()
    for clause in clauses:
        if isinstance(clause, ast.RdbDefLayerMap):
            mapped.add((clause.output.value, clause.object_type))
            mapped_inputs.add(_layer(clause.layer))
        else:
            head = clause.keywords[0]
            key = _ALIAS.get(head, head)
            if key in options and key not in _REPEAT:
                err("duplicate_option", "Conflicting or duplicate DEF option", clause)
            options[key] = clause
            if head == "NETMODE":
                validator.warning("semantic.rdb.def_example_spelling",
                                  "NETMODE occurs in a reference example; the documented keyword is NEWNETMODE", clause)
    if not mapped:
        err("missing_map", "DEF output requires at least one LAYERMAP", op)
    elif any(obj.startswith("NET:") or ":VIA_" in obj for _, obj in mapped) and "NETPROPERTYNAME" not in options:
        err("net_property", "Net or via backannotation requires NETPROPERTYNAME", op)

    def mode(key, default=None):
        return options[key].keywords[1] if key in options else default

    lookup = scoped_lookup(validator.scalar_values, scope, validator.symbol_table.guards)

    def precision_value(field):
        return field.value if isinstance(field, ast.NumberLiteral) else lookup(field)

    mask_layers = tuple(a.value for a in options["COMPONENTMASKSHIFT"].arguments) if "COMPONENTMASKSHIFT" in options else ()
    if mask_layers and static_file and not any("$" in n for n in mask_layers):
        _record(validator, scope, ("masks", dest.value), mask_layers, options["COMPONENTMASKSHIFT"],
                "semantic.rdb.def_mask_layers", "The component mask layer list differs for the same DEF file")
    for clause in clauses:
        for value, role in def_fields(clause):
            if role == "layer" and _layer(value) not in inputs:
                err("input", "The layer is not listed among this DEF operation's input layers", value)
            if role != "literal":
                validator._validate_value(value, scope, context=role)
        if isinstance(clause, ast.RdbDefLayerMap):
            continue
        head, args = clause.keywords[0], clause.arguments
        if head == "COMPONENTS":
            members, seen = [], set()
            for arg in args:
                if not isinstance(arg, ast.DfmClause):
                    layer = _layer(arg)
                    if layer in components:
                        err("component_layer", "A DEF component layer cannot be reused", arg)
                    members.append(layer)
                    components.add(layer)
                else:
                    key = arg.keywords[0]
                    if key in seen:
                        err("duplicate_option", "Conflicting or duplicate DEF option", arg)
                    seen.add(key)
                    if key == "MASKSHIFT":
                        digits = arg.arguments[0].text
                        if len(digits) > len(mask_layers) or any(x > "5" for x in digits):
                            err("maskshift", "MASKSHIFT needs digits from 0 to 5 within the component mask layer count", arg.arguments[0])
            if len(members) != 2:
                err("component_count", "COMPONENTS requires one compressed layer and one hierarchy layer", clause)
            elif len(set(members)) == 2 and all(name in mapped_inputs for name in members):
                err("hierarchy_map", "LAYERMAP cannot include both component layers; the hierarchy layer must be omitted", clause)
        elif head == "ARRAYVIASPACING":
            if mode("DETECTARRAYVIAS") != "YES":
                err("option_conflict", "ARRAYVIASPACING requires DETECTARRAYVIAS YES", clause)
            if args[0].value in spacing:
                err("spacing_layer", "Only one array spacing is allowed per LEF/DEF layer", args[0])
            spacing.add(args[0].value)
            if isinstance(args[1], ast.NumberLiteral) and args[1].value < 0:
                err("spacing", "Array via spacing must be nonnegative", args[1])
        elif head == "SPECIALNETATTRIBUTES" and mode("NEWNETMODE") != "SPECIALNETS":
            err("option_conflict", "SPECIALNETATTRIBUTES requires NEWNETMODE SPECIALNETS", clause)
        elif head == "OUTPUTLEF" and mode("VIAMODE", "DEF") == "DEF":
            err("option_conflict", "OUTPUTLEF cannot be used with VIAMODE DEF", clause)
        elif head in {"OUTPUTDEFPRECISION", "OUTPUTLEFPRECISION"}:
            n = precision_value(args[0])
            if n is None:
                continue
            if (n < 1 or not (isinstance(n, int) or n.is_integer()) or not integral_operand(args[0], lookup)
                    or head == "OUTPUTLEFPRECISION" and n not in _PRECISIONS):
                err("precision", "Invalid output precision for this DEF operation", args[0])
            elif head == "OUTPUTDEFPRECISION" and mode("DEFMODE", "ENH") == "ENH" and mode("VIAMODE") == "NEWLEF":
                lef = options.get("OUTPUTLEFPRECISION")
                y = precision_value(lef.arguments[0]) if lef else None
                if y in _PRECISIONS and integral_operand(lef.arguments[0], lookup) and (n not in _PRECISIONS or y % n):
                    err("precision", "DEF and LEF output precisions are incompatible", args[0])
        elif head in {"VIANAMEPREFIX", "VIASTACK"}:
            stack = tuple(a.value for a in args[:3]) if head == "VIASTACK" else ()
            if stack and not any("$" in n for n in stack) and not any(
                    all((layer, f"{group}:VIA_{role}") in mapped for layer, role in zip(stack, ("BOT", "CUT", "TOP")))
                    for group in ("NET", "FILL", "FILLOPC")):
                validator.warning("semantic.rdb.def_via_map", "The DEF via stack has no complete set of mapped via layers", clause)
            prefix = args[0] if not stack else args[3].arguments[0] if len(args) == 4 else None
            if prefix is None or "$" in prefix.value or scope.knows_variable(prefix.value):
                continue
            if any(c.isspace() or c in _BAD_PREFIX for c in prefix.value):
                err("via_prefix", "Invalid character in a DEF via prefix", prefix)
            if stack:
                global_prefix = options.get("VIANAMEPREFIX")
                if global_prefix and global_prefix.arguments[0].value == prefix.value:
                    err("via_prefix", "VIAPREFIX and VIANAMEPREFIX must differ", prefix)
                if not any("$" in n for n in stack):
                    _record(validator, scope, ("stack", stack), prefix.value, prefix, "semantic.rdb.def_via_prefix",
                            "The same DEF via stack has conflicting prefixes")
                    _record(validator, scope, ("prefix", prefix.value), stack, prefix, "semantic.rdb.def_via_prefix",
                            "Different DEF via stacks use the same prefix")
