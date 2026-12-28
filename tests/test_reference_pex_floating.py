"""Check complete floating-net listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


FLOATING = "PEX EXTRACT FLOATING NETS"
DEPTH = FLOATING + " REDUCED DEPTH"
DECKS = {FLOATING: (1, 2, 3, 4, 5, 6), DEPTH: (1, 2, 3)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexFloating(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            self.assertEqual(indices, tuple(range(1, len(pages[title])+1)))
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    words = list(re.finditer(r"\S+", src))
                    i = len(title.split())
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual(node.keywords, [w[0].upper() for w in words[:i]])
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    self.assertTrue(node.source_text == src.strip())
                    self.assertEqual(len(node.arguments), 2 if index <= 2 else 1)
                    for option in node.arguments:
                        first = words[i]
                        i += 1
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual(option.kind, first[0].upper())
                        if option.kind in {"SCALE", "THRESHOLD"}:
                            token = words[i]
                            i += 1
                            value, = option.arguments
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(token[0]))
                            self.assertEqual((value.start_offset, value.end_offset), token.span())
                            self.assertTrue(value.source_text == token[0])
                        else:
                            self.assertEqual(option.arguments, [])
                        start, end = first.start(), words[i-1].end()
                        self.assertEqual((option.start_offset, option.end_offset), (start, end))
                        self.assertTrue(option.source_text == src[start:end])
                    self.assertEqual(i, len(words))
