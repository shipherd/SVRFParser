"""Verify analog and digital reduction requests against external listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {"PEX REDUCE ANALOG": (1, 2, 3, 4, 5, 6, 7), "PEX REDUCE DIGITAL": (1, 2, 3, 4)}
VALIDATE = DECKS
_WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexReduceModes(CrossParserChecks):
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
                    rows = [list(_WORD.finditer(src, *line.span())) for line in re.finditer(r"[^\r\n]+", src)
                            if line[0].strip()]
                    self.assertEqual(len(tree.statements), len(rows))
                    for j, (node, words) in enumerate(zip(tree.statements, rows, strict=True)):
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                        self.assertTrue(node.source_text == src[words[0].start():words[-1].end()])
                        if j == 0:
                            self.assertEqual(node.keywords, title.split())
                            self.check_options(node, words)
                        elif words[2][0].upper() == "CC":
                            self.check_options(node, words)
                        else:
                            self.assertEqual([w[0].upper() for w in words[:3]], ["PEX", "REDUCE", "TICER"])
                            self.assertEqual(len(words), 4)
                            self.assertEqual(node.keywords, ["PEX", "REDUCE", "TICER"])
                            value, = node.arguments
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(words[3][0]))
                            self.assertEqual((value.start_offset, value.end_offset), words[3].span())

    def check_options(self, node, words):
        self.assertEqual(node.keywords, [w[0].upper() for w in words[:3]])
        i = 3
        for option in node.arguments:
            key = words[i]
            i += 1
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, key[0].upper())
            if option.kind in {"DELAY_ERROR", "NOISE_ERROR", "RATIO"}:
                token = words[i]
                i += 1
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(token[0]))
                self.assertEqual((value.start_offset, value.end_offset), token.span())
            else:
                self.assertIn(option.kind, {"YES", "NO", "FORCE"})
                self.assertEqual(option.arguments, [])
            self.assertEqual((option.start_offset, option.end_offset), (key.start(), words[i-1].end()))
        self.assertEqual(i, len(words))
