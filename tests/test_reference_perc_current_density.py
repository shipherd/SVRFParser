"""Check unmodified local current-density listings without storing source text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PERC LDL CD CONSTRAINT"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePercCurrentDensity(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 3)
        for index, count in ((1, 2), (2, 3), (3, 1)):
            with self.subTest(block=index):
                src = blocks[index - 1]
                tree, _ = self.trees(src)
                nodes = [n for n in tree.statements if isinstance(n, ast.Directive)
                         and n.keywords[:3] == TITLE.split()[:3]]
                self.assertEqual(len(nodes), count)
                rows = re.finditer(r"(?im)^[ \t]*(PERC\s+LDL\s+CD\b[^\r\n]*\S)", src)
                for node, row in zip(nodes, rows, strict=True):
                    self.assertEqual((node.start_offset, node.end_offset), row.span(1))
                    if len(node.arguments) == 1:
                        self.assertEqual(node.keywords, TITLE.split())
                        limit, = node.arguments
                    else:
                        self.assertEqual(node.keywords, TITLE.split()[:3])
                        layer, constraint = node.arguments
                        self.assertIsInstance(layer, ast.LayerRef)
                        self.assertEqual(constraint.kind, "CONSTRAINT")
                        limit, = constraint.arguments
                    self.assertEqual(limit.end_offset, node.end_offset)
                    if index == 1:
                        self.assertEqual(limit.kind, "VALUE")
                        number, = limit.arguments
                        self.assertIsInstance(number, ast.NumberLiteral)
                        self.assertEqual(number.value, float(src[number.start_offset:number.end_offset]))
                    else:
                        self.assertIsInstance(limit, ast.MacroCall)
                        self.assertEqual(limit.kind, "CMACRO")
