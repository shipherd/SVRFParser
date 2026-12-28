"""Static constraints on named hard and soft connectivity, without layout data."""

from . import ast
from .command_dictionary import DRC_LAYOUT_FORMATS, layout_system_contract
from .connectivity_zones import check_disconnects
from .semantic_connect_layers import ConnectivityLayers
from .semantic_derivations import Derivations
from .semantic_layer_sets import OriginalLayerSets
from .semantic_priorities import PriorityNetwork
from .preprocessor_guards import GuardIndex, compatible, coverage, coverage_excluding


def _usable(n):
    count = len(n.layers)
    if n.soft:
        return 2 <= count <= 33 and (not n.abut_also if n.via_layer is not None else count == 2)
    return 0 < count <= 32 and not n.abut_also and n.link_name is None


class _IncrementalMode:
    """Only literal, well-shaped settings establish the file's extraction mode."""

    def __init__(self):
        self.enabled, self.mask, self.outside, self.uncertain = set(), set(), set(), set()
        self.unknown = set()
        self.operations, self.disconnects = {}, {}

    def directive(self, node, region):
        keys, args = node.keywords, node.arguments
        if node.property_block is not None:
            return
        if keys[:3] == ["DRC", "INCREMENTAL", "CONNECT"]:
            if len(keys) == 4 and not args:
                if keys[3] == "YES":
                    self.enabled.add(region)
                elif keys[3] == "NO":
                    self.uncertain.add(region)
            elif keys[3:4] != ["WARNING"]:
                self.unknown.add(region)
                self.uncertain.add(region)
        elif keys == ["LABEL", "ORDER"] and args:
            self.operations.setdefault(region, []).append(node)
        elif keys == ["DISCONNECT"] and not args:
            self.disconnects.setdefault(region, []).append(node)
        elif keys[:2] == ["LAYOUT", "SYSTEM"]:
            values = keys[2:] + args
            if layout_system_contract(values):
                self.uncertain.add(region)
            elif values[0] in DRC_LAYOUT_FORMATS:
                self.mask.add(region)
            else:
                self.outside.add(region)

    def report(self, validator, opaque, closed):
        if self.disconnects and closed:
            # An unresolved input might enable incremental connectivity. A non-DRC
            # input does not participate in this warning, even in a different arm.
            covered = self.enabled | self.outside | set(opaque)
            for region, nodes in self.disconnects.items():
                status = coverage(covered, region)
                if status == 2:
                    continue
                for node in nodes:
                    if status == 0:
                        validator.warning("semantic.connect.disconnect_inactive",
                                          "DISCONNECT has no effect without DRC INCREMENTAL CONNECT YES", node)
                    else:
                        validator.warning("semantic.connect.disconnect_conditional",
                                          "DISCONNECT may have no effect: incremental connectivity is not established on every branch", node)
        if not self.enabled:
            return
        for region, nodes in self.operations.items():
            enabled = coverage_excluding(self.enabled, self.outside, region)
            if not enabled:
                continue
            definite = (enabled == 2 and coverage(self.mask, region) == 2
                        and not any(compatible(p, region) for p in self.uncertain))
            for node in nodes:
                op = "SCONNECT" if isinstance(node, ast.Connect) else "LABEL ORDER"
                if definite:
                    validator.error("semantic.connect.incremental_conflict",
                                    f"{op} is not allowed with DRC INCREMENTAL CONNECT YES in mask mode", node)
                else:
                    validator.warning("semantic.connect.incremental_conditional",
                                      f"{op} conflicts if DRC INCREMENTAL CONNECT YES applies in mask mode", node)


def validate_connectivity(validator, statements, *, closed=True, guards=None, track_inputs=True, track_sets=True,
                          track_derivations=True):
    guards = guards or GuardIndex(statements)
    root = guards.root
    pending = [(iter(statements), root)]
    opaque, names, rows = [], {}, {}
    mode = _IncrementalMode()
    layers = ConnectivityLayers(root) if track_inputs else None
    sets = OriginalLayerSets(root) if track_sets else None
    derivations = Derivations(root) if track_derivations else None
    devices = (Derivations(root, device=True) if track_derivations and validator.expression_contexts
               and validator.expression_contexts.has_device_layer else None)
    macros = validator.symbol_table.macro_layers
    if closed and derivations is not None:
        derivations.project(macros, guards)
    if closed and layers is not None:
        for frame, instance, namespace, path in macros.global_assignments:
            layers.copies.assignment(instance, guards.resolve(path), frame, namespace)
    has_soft = False
    while pending:
        body, region = pending[-1]
        n = next(body, None)
        if n is None:
            pending.pop()
        elif isinstance(n, ast.IfDef):
            tasks = []
            for side, arm in ((True, n.then_body), (False, n.else_body)):
                if arm:
                    child = guards.arm(region, id(n), side)
                    if child is not None:
                        tasks.append((iter(arm), child))
            pending.extend(reversed(tasks))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)):
            unknown = n.parse_status not in {"plaintext", "literal"}
            if unknown:
                opaque.append(region)
            if n.body:
                pending.append((iter(n.body), region))
        elif isinstance(n, (ast.Include, ast.MacroCall, ast.ErrorNode)):
            if not closed or n not in macros.assignment_only:
                opaque.append(region)
        elif isinstance(n, ast.Directive):
            mode.directive(n, region)
            if n.keywords == ["LABEL", "ORDER"] and n.arguments and n.property_block is None:
                if layers is not None:
                    layers.orders.append((n, region))
                if sets is not None:
                    sets.uses.append((n, region))
        elif isinstance(n, ast.LayerDef):
            if derivations is not None:
                derivations.define(n, region)
            if layers is not None:
                layers.alias(n, region)
            if sets is not None:
                sets.define(n, region)
        elif isinstance(n, ast.LayerAssignment) and n.expression is not None:
            if layers is not None:
                layers.copies.assignment(n, region)
            if derivations is not None:
                derivations.define(n, region)
        elif isinstance(n, ast.Device) and devices is not None:
            devices.uses.append((n, region))
        elif isinstance(n, ast.Attach) and n.layer and n.net:
            if derivations is not None:
                derivations.uses.append((n, region))
            if layers is not None:
                layers.attachments.append((n, region))
            if sets is not None:
                sets.uses.append((n, region))
        elif isinstance(n, ast.Connect):
            if not _usable(n):
                opaque.append(region)
                continue
            rows.setdefault(region, []).append(n)
            if devices is not None:
                devices.uses.append((n, region))
            if derivations is not None:
                derivations.uses.append((n, region))
            if sets is not None:
                sets.uses.append((n, region))
            if n.soft:
                has_soft = True
                mode.operations.setdefault(region, []).append(n)
    mode.report(validator, opaque, closed)
    if closed and mode.enabled and mode.disconnects:
        check_disconnects(validator, statements, guards, mode, opaque)
    if derivations is not None:
        derivations.report(validator, mode, opaque, closed)
        if devices is not None:
            devices.defs = derivations.defs
            devices.report(validator, mode, opaque, closed)
    if sets is not None:
        sets.report(validator)
    if layers is None or not (has_soft or layers.orders or layers.attachments):
        return
    layers.prepare(opaque)
    inputs = {}
    for owner, statements_here in rows.items():
        for n in statements_here:
            keys = layers.inputs(n, owner)
            if has_soft:
                inputs[n] = keys
            if n.soft:
                for key in keys:
                    if key is not None:
                        names.setdefault(key, None)
    layers.report_orders(validator, closed)
    layers.report_attachments(validator, closed)
    if not names:
        return

    network = PriorityNetwork(layers, names)
    work = [root]
    while work:
        region = work.pop()
        for soft in (False, True):
            for n in rows.get(region, ()):
                if n.soft != soft:
                    continue
                keys = inputs[n]
                if n.soft and closed and keys[0] is not None:
                    status = layers.status(keys[0], region, upper=True)
                    if not status:
                        validator.error("semantic.connect.upper_unconnected",
                                        "The upper layer has no hard connection or incoming soft connection", n.layer_site(0))
                    elif status == 1:
                        validator.warning("semantic.connect.upper_conditional",
                                          "An incoming connection for the upper layer is not guaranteed by the known branches", n.layer_site(0))
                network.row(n, region, keys)
        work.extend(reversed(region.arms.values()))
    network.report(validator)
