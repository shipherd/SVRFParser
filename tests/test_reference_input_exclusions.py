"""Verify whole exclusion listings using positions in the local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CELL = "EXCLUDE CELL"
DECKS = {title: (1,) for title in (
    "EXCLUDE ACUTE", "EXCLUDE ANGLED", CELL, "EXCLUDE OFFGRID", "EXCLUDE SKEW",
)}
VALIDATE = {CELL: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceInputExclusions(CrossParserChecks):
    def location(self, src, node, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for offset, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1 + src.count("\n", 0, offset), offset - src.rfind("\n", 0, offset)))

    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            self.assertEqual(len(pages[title]), 1)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    words = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
                    self.assertEqual(len(words), 4)
                    self.assertTrue([m[0].upper() for m in words[:2]] == title.split())
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertIsNone(node.property_block)
                    self.location(src, node, words[0].start(), words[-1].end())
                    want = []
                    for field, word in zip(node.arguments, words[2:], strict=True):
                        self.location(src, field, *word.span())
                        if title == CELL:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertTrue(field.name == word[0])
                        else:
                            self.assertIsInstance(field, ast.LayerRef)
                            self.assertTrue(field.name == word[0].upper())
                            want.append(("semantic.reference.undefined", "error", *word.span()))
                    self.check_diagnostics(src, want)
                    if title not in VALIDATE:
                        self.check_diagnostics(src, [(code, "warning", a, b) for code, _, a, b in want],
                                               strict=False)
                        prefix = "".join(f"LAYER {w[0]} {i}\n" for i, w in enumerate(words[2:], 1))
                        self.check(prefix + src)
