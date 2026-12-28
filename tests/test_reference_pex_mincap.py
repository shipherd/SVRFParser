"""Verify unmodified MINCAP and RONLY listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


MINCAP = "PEX REDUCE MINCAP"
RONLY = "PEX REDUCE RONLY"
DECKS = {MINCAP: (1, 2, 3), RONLY: (1, 2)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexMincap(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(len(blocks), len(indices))
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = blocks[index-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    words = list(re.finditer(r"\S+", src))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual(node.keywords, [w[0].upper() for w in words[:3]])
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    self.assertEqual(len(node.arguments), 2 if title == MINCAP else index - 1)
                    for i, (arg, word) in enumerate(zip(node.arguments, words[3:], strict=True)):
                        self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                        self.assertEqual(arg.source_text, word[0])
                        if title == MINCAP and i == 1 and index in (1, 2):
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(arg.value, float(word[0]))
                        else:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
