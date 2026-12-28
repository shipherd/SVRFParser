"""Verify the complete coupling-reduction listings using the external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX REDUCE CC"
DECKS = {TITLE: (1, 3, 4, 5, 7)}
VALIDATE = DECKS
_DUPLICATE = 6
_WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexReduceCC(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(len(blocks), 7)
        indices = tuple(i for i, src in enumerate(blocks, 1) if re.search(r"(?im)^\s*PEX\s+REDUCE\s+CC\b", src))
        self.assertEqual(indices, tuple(sorted((*DECKS[TITLE], _DUPLICATE))))
        for index in indices:
            with self.subTest(block=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                rows = [list(_WORD.finditer(src, *row.span())) for row in re.finditer(r"(?m)^[^/\r\n]+", src)]
                self.assertEqual(len(rows), 2 if index == _DUPLICATE else 1)
                for node, words in zip(tree.statements, rows, strict=True):
                    self.check_row(node, words)
                if index == _DUPLICATE:
                    second = rows[1]
                    self.check_diagnostics(src, [
                        ("semantic.pex.duplicate_reduce_cc", "error", second[0].start(), second[-1].end())])
                else:
                    self.check(src)

    def check_row(self, node, words):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, TITLE.split())
        self.assertEqual(node.keywords, [w[0].upper() for w in words[:3]])
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
        i = 3
        for option in node.arguments:
            key = words[i]
            i += 1
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, key[0].upper())
            if option.kind in {"ABSOLUTE", "RATIO", "SCALE"}:
                token = words[i]
                i += 1
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(token[0]))
                self.assertEqual((value.start_offset, value.end_offset), token.span())
            else:
                self.assertIn(option.kind, {"AND", "OR", "NO"})
                self.assertEqual(option.arguments, [])
            self.assertEqual((option.start_offset, option.end_offset), (key.start(), words[i-1].end()))
        self.assertEqual(i, len(words))
