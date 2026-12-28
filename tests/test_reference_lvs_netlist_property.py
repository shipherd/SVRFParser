"""Check netlist property listings against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


PROPERTY = "LVS NETLIST PROPERTY"
COMMENT = "LVS NETLIST COMMENT CODED PROPERTIES"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsNetlistProperty(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.blocks = dict(reference_pages(root, titles={PROPERTY, COMMENT}))

    def test_device_property_lists(self):
        src, = self.blocks[PROPERTY]
        tree, _ = self.trees(src)
        rows = list(re.finditer(r"(?im)^\s*LVS[ \t]+NETLIST[ \t]+PROPERTY\b[^\r\n]*", src))
        self.assertEqual(len(rows), 2)
        nodes = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == PROPERTY.split()]
        for node, row in zip(nodes, rows, strict=True):
            tokens = list(re.finditer(r"\S+", row[0].partition("//")[0]))
            self.assertEqual((node.start_offset, node.end_offset),
                             (row.start() + tokens[0].start(), row.start() + tokens[-1].end()))
            selector, *props = node.arguments
            self.assertIsInstance(selector, ast.DeviceSelector)
            self.assertIsNone(selector.component_subtype)
            self.assertEqual(selector.source_text, tokens[3][0])
            self.assertEqual(len(props), 6)
            for name, token in zip([selector.component_type, *props], tokens[3:], strict=True):
                self.assertIsInstance(name, ast.TraceName)
                self.assertEqual((name.name, name.source_text), (token[0], token[0]))
                self.assertEqual((name.start_offset, name.end_offset),
                                 (row.start() + token.start(), row.start() + token.end()))
        # The surrounding deck depends on external layers and trace configuration.
        self.check("\n".join(row[0] for row in rows))

    def test_comment_policy_device_example(self):
        # The second listing is netlist output, not an SVRF statement.
        src, _ = self.blocks[COMMENT]
        tree, _ = self.trees(src)
        device, = tree.statements
        self.assertIsInstance(device, ast.Device)
        header, body = src.split("[", 1)
        _, name, seed, *pins = header.split()
        self.assertEqual((device.device_name, device.seed_layer), (name.upper(), seed.upper()))
        self.assertEqual(len(device.pins), len(pins))
        self.assertEqual(device.source_text, src.strip())
        block = device.property_specification
        self.assertIsInstance(block, ast.PropertyBlock)
        self.assertEqual((block.start_offset, block.end_offset), (src.index("["), src.rindex("]") + 1))
        _, outputs = body.lstrip().splitlines()[0].split(None, 1)
        self.assertEqual(block.properties, [word.strip().upper() for word in outputs.split(",")])
