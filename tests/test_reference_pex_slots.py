"""Check the slot-handling listing directly from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexSlotsTests(CrossParserChecks):
    def test_complete_listing(self):
        title = "PEX SLOTS HANDLING"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={title}))[title]
        tokens = list(re.finditer(r"\S+", src))
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual(node.keywords, [t[0].upper() for t in tokens[:3]])
        self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
        layer, *options = node.arguments
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.start_offset, layer.end_offset), tokens[3].span())
        self.assertEqual((layer.name, layer.source_text), (tokens[3][0].upper(), tokens[3][0]))
        self.assertEqual([opt.kind for opt in options], ["COUNT_THRESHOLD", "AREA_RATIO"])
        for option, key, operand in zip(options, tokens[4::2], tokens[5::2], strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, key[0].upper())
            self.assertEqual((option.start_offset, option.end_offset), (key.start(), operand.end()))
            value, = option.arguments
            self.assertIsInstance(value, ast.NumberLiteral)
            self.assertEqual((value.value, value.source_text), (float(operand[0]), operand[0]))
            self.assertEqual((value.start_offset, value.end_offset), operand.span())
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *tokens[3].span())])
