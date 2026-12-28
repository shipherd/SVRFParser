"""Opt-in checks for complete circle examples in the local reference."""

import os
from pathlib import Path
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


ANALYZE = "DFM CIRCLE ANALYZE"
GENERATE = "DFM CIRCLE GENERATE"
COUNTS = {ANALYZE: ((1, 0), (1, 0), (1, 0)), GENERATE: ((0, 3), (0, 1), (0, 1), (2, 2))}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class CircleReferenceTests(CrossParserChecks):
    def test_complete_blocks(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=COUNTS))
        self.assertEqual(pages.keys(), COUNTS.keys())
        for title, expected in COUNTS.items():
            for index, (src, counts) in enumerate(zip(pages[title], expected, strict=True), 1):
                with self.subTest(title=title, index=index):
                    tree, _ = self.trees(src)
                    ops = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op in COUNTS]
                    self.assertEqual(tuple(sum(n.op == key for n in ops) for key in (ANALYZE, GENERATE)), counts)
                    for op in ops:
                        self.assertEqual(len(op.operands), 2 if op.op == GENERATE else 1)
                        self.assertIsInstance(op.operands[0], ast.LayerRef)
                        if op.op == GENERATE:
                            self.assertIsInstance(op.operands[1], ast.NumberLiteral)
                        for opt in op.modifiers:
                            self.assertIsInstance(opt, ast.GeometryOption)
                            if opt.kind == "BY PROPERTY":
                                label, = opt.arguments
                                self.assertIsInstance(label, ast.DfmPropertyLabel)
                                self.assertTrue(label.name == label.source_text)
                    if title == ANALYZE or index == 4:
                        self.check(src)
