"""Check complete case-preservation examples against their original token spans."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LAYOUT PRESERVE CASE"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutPreserveCase(CrossParserChecks):
    def test_worked_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 5)
        for index, src in enumerate(blocks, 1):
            with self.subTest(title=TITLE, block=index):
                tree, _ = self.trees(src)
                self.check(src)
                words = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
                self.assertTrue(tree.statements)
                for node in tree.statements:
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, ["LAYOUT", "PRESERVE"])
                    length = 4 if words[2][0].upper() == "CASE" else 5
                    row, words = words[:length], words[length:]
                    self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                    for field, word in zip(node.arguments, row[2:], strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), (word[0].upper(), []))
                        self.assertEqual((field.start_offset, field.end_offset), word.span())
                self.assertFalse(words)
