"""Exercise the unmodified fill layer listing from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutFillLayers(CrossParserChecks):
    def test_fill_layer_listing(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        title, alias = "LAYOUT FILL LAYER", "LAYOUT DUMMY LAYER"
        pages = dict(reference_pages(root, titles={title, alias}))
        self.assertEqual(pages[alias], [])
        src, = pages[title]
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        words = [m for m in re.finditer(r"//[^\n]*|\S+", src) if not m[0].startswith("//")]
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
        pattern, layer = node.arguments
        self.assertIsInstance(pattern, ast.StringLiteral)
        self.assertIn("*", pattern.value)
        self.assertTrue(pattern.value == words[-2][0][1:-1])
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertTrue(layer.name == words[-1][0].upper())
        for field, token in zip(node.arguments, words[3:], strict=True):
            self.assertEqual((field.start_offset, field.end_offset), token.span())
        self.check(src, "semantic.reference.undefined", words[-1][0])
