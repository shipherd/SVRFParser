"""Local checks for LVS DEVICE TYPE and LVS MAP DEVICE."""

from . import ast
from .lvs_devices import MAP, TYPE
from .name_syntax import ascii_name_key as fold


# TYPE uses classification keywords, whereas MAP uses component names.
_MOS_TYPES = frozenset(
    "MOS NMOS PMOS ENH ENHANCEMENT DEPL DEPLETION "
    "LDDMOS LDDNMOS LDDPMOS LDDENH LDDENHANCEMENT LDDDEPL LDDDEPLETION".split()
)
_MOS_COMPONENTS = frozenset("M MN MP ME MD LDD LDDN LDDP LDDE LDDD".split())
BUILTIN_COMPONENTS = _MOS_COMPONENTS | frozenset("J L D C R Q V".split())


def _name(atom):
    return atom.value if isinstance(atom, ast.StringLiteral) else atom.name


def _validate_type(v, args):
    builtin = fold(_name(args[0]))
    if builtin in _MOS_TYPES:
        required, optional = {"S", "G", "D"}, "B"
    elif builtin == "BIPOLAR":
        required, optional = {"C", "B", "E"}, "S"
    elif builtin in {"CAPACITOR", "DIODE", "RESISTOR"}:
        required, optional = {"POS", "NEG"}, None
    else:
        v.error("semantic.lvs_device.builtin_type", "Unknown built-in device type", args[0])
        return

    block = next((arg for arg in args if isinstance(arg, ast.BracketExpr)), None)
    if block is None:
        return
    pins, users = set(), set()
    for item in block.items:
        pin, user = fold(_name(item.builtin_pin)), fold(_name(item.user_pin))
        if pin not in required and pin != optional:
            v.error("semantic.lvs_device.unknown_pin", "Invalid pin for this built-in type", item.builtin_pin)
            return
        if pin in pins or user in users:
            site = item.builtin_pin if pin in pins else item.user_pin
            v.error("semantic.lvs_device.duplicate_pin", "Repeated pin in device mapping", site)
            return
        pins.add(pin)
        users.add(user)
    if not required <= pins:
        v.error("semantic.lvs_device.missing_pin", "Missing required built-in pin mapping", block)


def _component(atom, types):
    name = _name(atom)
    key = fold(name)
    if key in _MOS_COMPONENTS:
        return "M", key
    if key in BUILTIN_COMPONENTS:
        return key, key
    return None, name if types else key


def _validate_map(v, old, new, types, subtypes):
    left, right = old.component_subtype, new.component_subtype
    if left is None and right is None:
        v.error("semantic.lvs_device.missing_subtype", "Specify at least one device subtype", new)
        return
    old_family, old_type = _component(old.component_type, types)
    new_family, new_type = _component(new.component_type, types)
    if old_family != new_family:
        v.error("semantic.lvs_device.incompatible_types", "Incompatible device component types", new.component_type)
    elif old_type == new_type and left is not None and right is not None:
        a, b = _name(left), _name(right)
        if (a == b if subtypes else fold(a) == fold(b)):
            v.error("semantic.lvs_device.identical_map", "Device mapping must change the type or subtype", new)


def validate(v, node, *, types=False, subtypes=False):
    command = tuple(node.keywords)
    if command == TYPE:
        _validate_type(v, node.arguments)
    elif command == MAP:
        _validate_map(v, node.arguments[0], node.arguments[1], types, subtypes)
