"""Check LVS DEVICE TYPE pin correspondence during layout extraction."""

from collections import defaultdict

from . import ast
from .command_dictionary import DRC_LAYOUT_FORMATS, layout_system_contract
from .lvs_devices import TYPE
from .name_syntax import ascii_name_key as fold
from .preprocessor_guards import (
    compatible, configuration_rows, coverage, coverage_excluding, intersection, witnessed,
)
from .semantic_device_types import _MOS_TYPES, _name


def _literal(name):
    return bool(name) and not any(c in name for c in "$*?")


def _roles(device):
    if not device.seed_layer or device.cmacro or not device.pins:
        return None
    roles = set()
    for _, role in device.pins:
        if not _literal(role) or fold(role) in roles:
            return None
        roles.add(fold(role))
    return roles


def _requested(args):
    kind = fold(_name(args[0]))
    if kind in _MOS_TYPES:
        required, optional = ("S", "G", "D"), "B"
        aliases = ("SOURCE", "GATE", "DRAIN")
    elif kind == "BIPOLAR":
        required, optional = ("C", "B", "E"), "S"
        aliases = ("COLLECTOR", "BASE", "EMITTER")
    elif kind in {"CAPACITOR", "DIODE", "RESISTOR"}:
        required, optional = ("POS", "NEG"), None
        aliases = ("P", "N")
    else:
        return ()
    block = next((a for a in args if isinstance(a, ast.BracketExpr)), None)
    if block is None:
        return [(pin, alias, None) for pin, alias in zip(required, aliases)]

    # Invalid local lists already have their own diagnostics. Mapped user
    # names are literal, not synonyms for the corresponding built-in pins.
    pins, users, result = set(), set(), []
    for item in block.items:
        pin, user = fold(_name(item.builtin_pin)), fold(_name(item.user_pin))
        if pin in pins or user in users or (pin not in required and pin != optional) or not _literal(user):
            return ()
        pins.add(pin)
        users.add(user)
        result.append((user, None, item.user_pin))
    return result if pins.issuperset(required) else ()


def _missing(declarations, user, pins, query, excluded, cases):
    missing = [set() for _ in pins]
    possible = [set() for _ in pins]
    for element, region, roles in declarations:
        if not compatible(region, query):
            continue
        if element != user and coverage(cases, query, within=region):
            continue
        known = roles is not None and witnessed(query, region)
        for i, (name, alias, _) in enumerate(pins):
            if not known or name in roles or alias in roles:
                possible[i].add(region)
            else:
                missing[i].add(region)
    # A competing declaration can mask a finding only where it is reachable.
    return {i for i, owners in enumerate(missing)
            if owners and coverage_excluding(owners, excluded | possible[i], query)}


def check(v, statements):
    declarations, requests = defaultdict(list), []
    geometric, excluded, cases = set(), set(), set()
    for n, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(n, ast.Device):
            element = n.device_type if n.device_type is not None else n.device_name
            if _literal(element):
                declarations[fold(element)].append((element, region, _roles(n) if certain else None))
        elif isinstance(n, ast.Directive):
            words = tuple(n.keywords)
            if words[:2] == ("LAYOUT", "SYSTEM"):
                values = n.keywords[2:] + n.arguments
                if certain and not layout_system_contract(values) and values[0] in DRC_LAYOUT_FORMATS:
                    geometric.add(region)
                else:
                    excluded.add(region)
            elif words == ("LAYOUT", "CASE", "YES"):
                cases.add(region)
            elif words[:3] == ("LVS", "COMPARE", "CASE") and "STRICT" not in words:
                if any(x in ("YES", "TYPES") for x in n.keywords[3:] + n.arguments):
                    cases.add(region)
            elif certain and words == TYPE:
                sides = {a.kind for a in n.arguments if isinstance(a, ast.GeometryOption)}
                if sides != {"SOURCE"}:
                    requests.append((n.arguments, region))

    if not geometric or not declarations:
        return
    for args, region in requests:
        pins = _requested(args)
        if not pins:
            continue
        queries = {intersection(region, fmt) for fmt in geometric if witnessed(region, fmt)}
        queries.discard(None)
        mapped = set()
        for user in args[1:]:
            if not isinstance(user, (ast.TraceName, ast.StringLiteral)):
                break
            name = _name(user)
            entries = declarations.get(fold(name))
            if not entries:
                continue
            for query in queries:
                missing = _missing(entries, name, pins, query, excluded, cases)
                if missing and pins[0][2] is None:
                    v.warning("semantic.lvs_device.missing_builtin_pin",
                              "DEVICE lacks a required built-in pin for this type", user)
                    break
                mapped.update(missing)
        for i in sorted(mapped):
            v.error("semantic.lvs_device.missing_user_pin",
                    "Mapped user pin is absent from DEVICE", pins[i][2])
