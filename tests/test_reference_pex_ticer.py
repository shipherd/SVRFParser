"""Check typed TICER operands against the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {"PEX REDUCE TICER": (1, 2, 3)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexTicer(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(indices, tuple(range(1, len(blocks) + 1)))
            for index in indices:
                with self.subTest(topic=title, block=index):
                    src = blocks[index-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    tokens = list(re.finditer(r"\S+", src))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual([t[0].upper() for t in tokens[:3]], node.keywords)
                    self.check_span(node, src, tokens[0], tokens[-1])
                    operands = tokens[3:]
                    if index == 1:
                        frequency, option = node.arguments
                        self.check_number(frequency, src, operands.pop(0))
                    else:
                        option, = node.arguments
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, operands[0][0].upper())
                    self.check_span(option, src, operands[0], operands[-1])
                    if index == 3:
                        self.assertEqual(len(operands), 1)
                        self.assertEqual((option.kind, option.arguments), ("NO", []))
                        continue
                    self.assertEqual(option.kind, "MAXDEG")
                    self.assertEqual(len(operands), 2)
                    value, = option.arguments
                    if index == 1:
                        self.check_number(value, src, operands[1])
                    else:
                        self.assertIsInstance(value, ast.GeometryOption)
                        self.assertEqual((value.kind, value.arguments), ("AUTO", []))
                        self.assertEqual(value.kind, operands[1][0].upper())
                        self.check_span(value, src, operands[1], operands[1])

    def check_number(self, value, src, token):
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual(value.value, float(token[0]))
        self.check_span(value, src, token, token)

    def check_span(self, value, src, first, last):
        self.assertEqual((value.start_offset, value.end_offset), (first.start(), last.end()))
        self.assertTrue(value.source_text == src[first.start():last.end()])
