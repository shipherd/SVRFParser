"""Check the original conversion listings without embedding reference text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CIRCLE = "LAYOUT CONVERT CIRCLE"
SAMPLE = "LAYOUT CONVERT MULTIGON SAMPLE"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutCurves(CrossParserChecks):
    def test_worked_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={CIRCLE, SAMPLE}))
        for title in (CIRCLE, SAMPLE):
            with self.subTest(title=title, block=1):
                # The second circle block is output, not SVRF.
                src = pages[title][0]
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 2 if title == CIRCLE else 1)
                node = tree.statements[-1]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                tokens = list(re.finditer(r"\S+", src))
                first = tokens[-4 if title == CIRCLE else -6]
                self.assertEqual((node.start_offset, node.end_offset), (first.start(), tokens[-1].end()))
                arg, = node.arguments
                if title == SAMPLE:
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual(arg.kind, tokens[-2][0].upper())
                    self.assertEqual((arg.start_offset, arg.end_offset), (tokens[-2].start(), tokens[-1].end()))
                    arg, = arg.arguments
                self.check(src)
                self.assertIsInstance(arg, ast.NumberLiteral)
                self.assertEqual((arg.start_offset, arg.end_offset), tokens[-1].span())
                self.assertEqual(arg.value, float(tokens[-1][0]))
