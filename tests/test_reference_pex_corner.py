"""Check complete corner and density statements from the local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CUSTOM = "PEX CORNER CUSTOM"
OUTSIDE = "PEX DENSITY OUTSIDE"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexCorner(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.blocks = dict(reference_pages(root, titles={CUSTOM, OUTSIDE}))

    def check_block(self, title, index):
        src = self.blocks[title][index - 1]
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        words = [m for m in re.finditer(r"//[^\n]*|\S+", src) if not m[0].startswith("//")]
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))

        def check_field(field, i):
            token = words[i]
            self.assertEqual(field.start_offset, token.start())
            i += 1
            if isinstance(field, ast.GeometryOption):
                self.assertEqual(field.kind, token[0].upper())
                for child in field.arguments:
                    i = check_field(child, i)
            elif isinstance(field, ast.NumberLiteral):
                self.assertEqual(field.value, float(token[0]))
            else:
                self.assertIsInstance(field, ast.TraceName)
                self.assertEqual(field.name, token[0])
            self.assertEqual(field.end_offset, words[i - 1].end())
            return i

        i = len(node.keywords)
        for field in node.arguments:
            i = check_field(field, i)
        self.assertEqual(i, len(words))
        return node.arguments

    def test_complete_corner_blocks(self):
        self.assertEqual(len(self.blocks[CUSTOM]), 2)
        for index, corners, variations, adjustments in ((1, 1, 1, 1), (2, 2, 4, 8)):
            with self.subTest(index=index):
                args = self.check_block(CUSTOM, index)
                self.assertTrue(all(isinstance(n, ast.TraceName) for n in args[:corners]))
                if index == 2:
                    reference = args[corners]
                    self.assertEqual(reference.kind, "REFERENCE")
                    self.assertEqual(len(reference.arguments), corners)
                groups = args[corners + (index == 2):]
                self.assertEqual(len(groups), variations)
                count = 0
                for group in groups:
                    self.assertEqual(group.kind, "VARIATION")
                    layer, *parameters = group.arguments
                    self.assertIsInstance(layer, ast.TraceName)
                    self.assertTrue(parameters)
                    for field in parameters:
                        mode, = field.arguments
                        self.assertEqual(mode.kind, "DELTA")
                        self.assertEqual(len(mode.arguments), corners)
                        self.assertTrue(all(isinstance(v, ast.NumberLiteral) for v in mode.arguments))
                        count += 1
                self.assertEqual(count, adjustments)

    def test_complete_density_block(self):
        self.assertEqual(len(self.blocks[OUTSIDE]), 1)
        value, = self.check_block(OUTSIDE, 1)
        self.assertIsInstance(value, ast.NumberLiteral)
