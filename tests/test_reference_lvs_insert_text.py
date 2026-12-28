"""Check unmodified local insertion examples without storing deck contents."""

import os
from pathlib import Path
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS SPICE INSERT TEXT"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsInsertText(CrossParserChecks):
    def test_complete_insertions(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 2)
        for index, src in enumerate(blocks, 1):
            with self.subTest(index=index):
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, ["LVS", "SPICE", "INSERT"])
                self.assertEqual(len(node.arguments), 2 if index == 1 else 1)
                text = node.arguments[0]
                self.assertEqual(text.kind, "SOURCE TEXT")
                block, = text.arguments
                self.assertIsInstance(block, ast.OperationClause)
                self.assertEqual((block.start_offset, block.end_offset), (src.index("["), src.rindex("]") + 1))
                self.assertEqual(block.text, src[block.start_offset:block.end_offset])
                self.assertEqual(node.end_offset, len(src.rstrip()))
                if index == 1:
                    target = node.arguments[1]
                    self.assertEqual(target.kind, "SUBCIRCUIT")
                    cell, = target.arguments
                    self.assertEqual(cell.name, src[cell.start_offset:cell.end_offset])
