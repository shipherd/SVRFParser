"""Check the complete local LVS supply listings without embedding their text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, lvs_supplies
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {"LVS POWER NAME": (1,), "LVS GROUND NAME": (1,)}
VALIDATE = dict(DECKS)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsSupplies(CrossParserChecks):
    def location(self, src, node, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, src[start:end])
        self.assertEqual((node.line, node.col), (src.count("\n", 0, start)+1, start-src.rfind("\n", 0, start)))
        self.assertEqual((node.end_line, node.end_col), (src.count("\n", 0, end)+1, end-src.rfind("\n", 0, end)))

    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(range(1, len(blocks)+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    words = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
                    self.assertEqual(len(words), 5)
                    self.assertEqual([m[0].upper() for m in words[:3]], title.split())
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertIsNone(node.property_block)
                    self.location(src, node, words[0].start(), words[-1].end())
                    for (role, arg), word in zip(lvs_supplies.fields(node), words[3:], strict=True):
                        self.assertEqual(role, "literal")
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, word[0])
                        self.location(src, arg, *word.span())
                    self.assertIn(index, VALIDATE[title])
                    self.check_diagnostics(src, [])
