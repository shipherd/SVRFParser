"""Check the SVRF side of the local SPICE and pin-discard examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_device_fields import missing_device_layers
from tests.reference_worked import reference_pages


_MULTIPLIER = "LVS SPICE MULTIPLIER NAME"
_REPLICATE = "LVS SPICE REPLICATE DEVICES"
_DISCARD = "LVS DISCARD PINS BY DEVICE"

_TRACE = re.compile(r"(?im)^TRACE PROPERTY\s+(\w+)\s+(\w+)\s+(\w+)\s+(\d+)")
_REDUCE = re.compile(
    r"(?im)^(?P<head>LVS REDUCE PARALLEL \w+)\s+(?P<mode>YES|NO)"
    r"(?:\s*(?P<block>\[\s*(?P<control>EFFECTIVE\s+(?P<prop>\w+))\s+"
    r"(?P<target>\w+)\s*=\s*(?P<func>\w+)\s*\(\s*(?P<arg>\w+)\s*(?P<close>\))\s*\]))?"
)
_DEVICE = re.compile(
    r"(?im)^DEVICE\s+(\w+)(?:\((\w+)\))?\s+(\w+)"
    r"((?:[ \t]+\w+(?:\(\w+\))?)+)(?=[ \t]*//)"
)
_PIN_COUNTS = {1: (3,), 3: (3, 4), 5: (2,), 7: (2,), 9: (3, 4), 11: (3,), 13: (2,)}


def _site(match, first=0, last=None):
    return dict(start_offset=match.start(first), end_offset=match.end(first if last is None else last))


def _trace(row):
    component = ast.TraceName(row[1], **_site(row, 1))
    selector = ast.DeviceSelector(component, **_site(row, 1))
    fields = []
    for i, kind in enumerate(("SOURCE", "LAYOUT"), 2):
        value = ast.TraceName(row[i], **_site(row, i))
        fields.append(ast.TraceField(kind, value, **_site(row, i)))
    tolerance = ast.NumberLiteral(float(row[4]), **_site(row, 4))
    fields.append(ast.TraceField("TOLERANCE1", tolerance, **_site(row, 4)))
    return ast.TraceProperty(row[1], fields, selector, **_site(row))


def _reduction(row):
    args = [ast.GeometryOption(row["mode"].upper(), [], **_site(row, "mode"))]
    block = None
    if row["block"]:
        prop = ast.TraceName(row["prop"], **_site(row, "prop"))
        control = ast.GeometryOption("EFFECTIVE", [prop], **_site(row, "control"))
        arg = ast.LayerRef(row["arg"].upper(), **_site(row, "arg"))
        call = ast.FuncCall(row["func"].upper(), [arg], **_site(row, "func", "close"))
        assignment = ast.LayerAssignment(row["target"].upper(), call, **_site(row, "target", "close"))
        block = ast.PropertyBlock([prop.name.upper()], [assignment], [control], **_site(row, "block"))
        args.append(row["block"])
    return ast.Directive(row["head"].upper().split(), args, block, **_site(row))


def _devices(src):
    for row in _DEVICE.finditer(src):
        kind = row[1].upper() if row[2] else None
        name = (row[2] or row[1]).upper()
        pins = [(layer, role or None) for layer, role in re.findall(r"(\w+)(?:\((\w+)\))?", row[4].upper())]
        yield ast.Device(kind, name, row[3].upper(), pins, **_site(row))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsSpice(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={_MULTIPLIER, _REPLICATE, _DISCARD}))

    def assert_statements(self, actual, expected):
        self.assertEqual(len(actual), len(expected))
        for node, want in zip(actual, expected, strict=True):
            self.assertTrue(want.structurally_equal(node), f"Incorrect fields at offset {want.start_offset}")
            self.assertEqual([(n.start_offset, n.end_offset) for n in node.walk()],
                             [(n.start_offset, n.end_offset) for n in want.walk()])

    def check_spice(self, src, expected, trace_count):
        traces = [_trace(row) for row in _TRACE.finditer(src)]
        self.assertEqual(len(traces), trace_count)
        tree, _ = self.trees(src)
        self.assert_statements(tree.statements, expected + traces)
        self.check(src)

    def test_multiplier_names(self):
        blocks = self.pages[_MULTIPLIER]
        self.assertEqual(len(blocks), 8)
        # Each rule block is followed by a SPICE instance listing.
        for index, count in ((1, 1), (3, 2), (5, 1), (7, 1)):
            with self.subTest(block=index):
                src = blocks[index - 1]
                row = re.match(_MULTIPLIER + r'((?:[ \t]+"[^"]+")+)', src, re.I)
                self.assertIsNotNone(row)
                names = [ast.StringLiteral(m[1], **_site(m))
                         for m in re.compile(r'"([^"]+)"').finditer(src, *row.span(1))]
                self.assertEqual(len(names), count)
                directive = ast.Directive(_MULTIPLIER.split(), names, **_site(row))
                self.check_spice(src, [directive], 1 if index == 7 else 0)

    def test_replicate_devices(self):
        blocks = self.pages[_REPLICATE]
        self.assertEqual(len(blocks), 7)
        # Only these two blocks are rules; the others are input/output netlists.
        for index, trace_count in ((2, 2), (5, 1)):
            with self.subTest(block=index):
                src = blocks[index - 1]
                row = re.match(_REPLICATE + r"\s+(YES)\b", src, re.I)
                self.assertIsNotNone(row)
                directive = ast.Directive(row[0].upper().split(), **_site(row))
                reduction, = _REDUCE.finditer(src)
                self.assertEqual(bool(reduction["block"]), index == 5)
                self.check_spice(src, [directive, _reduction(reduction)], trace_count)

    def test_lpi_in_description(self):
        (_, blocks), = reference_pages(self.root, titles={_REPLICATE}, all_pre=True)
        self.assertTrue(blocks[2:] == self.pages[_REPLICATE], "Expected two unmarked programs before the examples")
        for index, src in enumerate(blocks[:2], 1):
            with self.subTest(pre=index):
                mode = re.match(_REPLICATE + r"\s+(LPI)\b", src, re.I)
                self.assertIsNotNone(mode)
                prop = re.search(r"(?im)^LVS PROPERTY\s+(\w+)\s+(\w+)\s*(\[[^]]+\])", src)
                self.assertIsNotNone(prop)
                tree, _ = self.trees(src)
                replicate, init = tree.statements
                self.assert_statements([replicate], [ast.Directive(_REPLICATE.split(), [mode[1]], **_site(mode))])
                self.assertEqual(init.keywords, ["LVS", "PROPERTY", prop[1].upper()])
                self.assertEqual((init.start_offset, init.end_offset), prop.span())
                selector, original = init.arguments
                expected = ast.DeviceSelector(ast.TraceName(prop[2], **_site(prop, 2)), **_site(prop, 2))
                self.assert_statements([selector], [expected])
                self.assertTrue(original == prop[3])
                block = init.property_block
                self.assertIsInstance(block, ast.PropertyBlock)
                self.assertEqual((block.start_offset, block.end_offset), prop.span(3))
                targets = re.findall(r"(\w+)\s*=", prop[3])
                self.assertEqual(len(targets), (7, 2)[index - 1])
                self.assertTrue([stmt.name for stmt in block.body] == [name.upper() for name in targets])
                self.check(src)

    def test_discard_device_listings(self):
        blocks = self.pages[_DISCARD]
        self.assertEqual(len(blocks), 14)
        # The odd blocks declare devices. The even blocks are netlists.
        for index, counts in _PIN_COUNTS.items():
            with self.subTest(block=index):
                src = blocks[index - 1]
                devices = list(_devices(src))
                self.assertEqual(tuple(len(d.pins) for d in devices), counts)
                tree, _ = self.trees(src)
                self.assert_statements(tree.statements, devices)
                self.check_diagnostics(src, missing_device_layers(src, len(counts)))

    def test_discard_with_context(self):
        # The setting is in the prose, and the listings assume existing layers.
        for index in _PIN_COUNTS:
            with self.subTest(block=index):
                listing = self.pages[_DISCARD][index - 1]
                layers = set()
                for device in _devices(listing):
                    layers.add(device.seed_layer)
                    layers.update(name for name, _ in device.pins)
                prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(layers), 1))
                setting = _DISCARD + " YES"
                src = prefix + setting + "\n" + listing
                directive = ast.Directive(_DISCARD.split(), ["YES"], start_offset=len(prefix),
                                          end_offset=len(prefix) + len(setting))
                tree, _ = self.trees(src)
                self.assert_statements(tree.statements[len(layers):], [directive, *_devices(src)])
                self.check(src)
