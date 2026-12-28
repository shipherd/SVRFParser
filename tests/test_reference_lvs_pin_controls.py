"""Check full pin-control listings from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_device_fields import missing_device_layers
from tests.reference_worked import reference_pages


IGNORE = "LVS IGNORE DEVICE PIN"
SWAP = "LVS BUILTIN DEVICE PIN SWAP"

_IGNORE = re.compile(r"(?im)^(LVS\s+IGNORE\s+DEVICE\s+PIN\s+"
                     r"(?P<selector>(?P<type>\w+)\s*\(\s*(?P<model>\w+)\s*\))\s+(?P<pin>\w+))\s*$")
_SWAP = re.compile(r"(?im)^(LVS\s+BUILTIN\s+DEVICE\s+PIN\s+SWAP\s+(YES|NO))\s*$")
_DEVICE = re.compile(r"(?im)^(DEVICE\s+(\w+)(?:\s*\(\s*(\w+)\s*\))?\s+(\w+)"
                     r"((?:\s+\w+\s*\(\s*\w+\s*\))+))[ \t]*\r?$")
_PIN = re.compile(r"(\w+)\s*\(\s*(\w+)\s*\)")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsPinControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={IGNORE, SWAP}))

    def test_ignore_full_listing(self):
        # The first block is a pair of netlists, not rule-file input.
        _, src = self.pages[IGNORE]
        match = _IGNORE.search(src)
        self.assertIsNotNone(match)
        tree, _ = self.trees(src)
        directive, = tree.statements
        self.assertIsInstance(directive, ast.Directive)
        self.assertEqual(directive.keywords, IGNORE.split())
        selector, pin = directive.arguments
        self.assertIsInstance(selector, ast.DeviceSelector)
        for field, group in ((directive, 1), (selector, "selector")):
            self.assertEqual((field.start_offset, field.end_offset), match.span(group))
        for field, group in ((selector.component_type, "type"), (selector.component_subtype, "model"), (pin, "pin")):
            self.assertIsInstance(field, ast.TraceName)
            self.assertEqual(field.name, match[group])
            self.assertEqual((field.start_offset, field.end_offset), match.span(group))
        self.check(src)

    def test_swap_full_listings(self):
        # The first two demonstrate the pin layers only. Block 4 is report output.
        self.assertEqual(len(self.pages[SWAP]), 4)
        for index, count in ((1, 3), (2, 3), (3, 1)):
            with self.subTest(block=index):
                src = self.pages[SWAP][index - 1]
                rows = list(_DEVICE.finditer(src))
                self.assertEqual(len(rows), count)
                tree, _ = self.trees(src)
                devices, tail = tree.statements[:count], tree.statements[count:]
                for row, device in zip(rows, devices, strict=True):
                    self.assertIsInstance(device, ast.Device)
                    self.assertEqual((device.start_offset, device.end_offset), row.span(1))
                    self.assertEqual(device.device_type, row[2].upper() if row[3] else None)
                    self.assertEqual(device.device_name, (row[3] or row[2]).upper())
                    self.assertEqual(device.seed_layer, row[4].upper())
                    self.assertEqual(device.pins, _PIN.findall(row[5].upper()))
                if index == 3:
                    match = _SWAP.search(src)
                    self.assertIsNotNone(match)
                    directive, = tail
                    self.assertIsInstance(directive, ast.Directive)
                    self.assertEqual(directive.keywords, SWAP.split())
                    self.assertEqual(directive.arguments, [match[2].upper()])
                    self.assertEqual((directive.start_offset, directive.end_offset), match.span(1))
                else:
                    self.assertFalse(tail)
                self.check_diagnostics(src, missing_device_layers(src, count))

    def test_swap_with_declared_layers(self):
        # Derive missing context directly from the listings, not the parsed trees.
        for index in (1, 2, 3):
            with self.subTest(block=index):
                src = self.pages[SWAP][index - 1]
                layers = set()
                for row in _DEVICE.finditer(src):
                    layers.add(row[4].upper())
                    layers.update(layer for layer, _ in _PIN.findall(row[5].upper()))
                self.assertTrue(layers)
                prefix = "".join(f"LAYER {name} {number}\n" for number, name in enumerate(sorted(layers), 1))
                self.check(prefix + src)
