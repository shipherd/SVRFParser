"""Check located capacitance exclusions in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


BASE = "PEX IGNORE CAPACITANCE"
VIANAME = BASE + " VIANAME"
DECKS = {BASE: (1, 2, 3), VIANAME: (1,)}
VALIDATE = {}  # These blocks use external layer declarations.
FLAGS = {"ALL", "SUBSTRATE", "INTRINSIC", "FRINGE", "PLATE", "COUPLING", "NEARBODY", "DEVICE", "ENDCAP"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexIgnCapacitance(CrossParserChecks):
    def test_topic_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        worked = dict(reference_pages(root, titles=DECKS))
        pages = dict(reference_pages(root, titles=DECKS, all_pre=True))
        for title, indices in DECKS.items():
            self.assertEqual(tuple(range(1, len(worked[title])+1)), indices)
            self.assertEqual(len(pages[title]), 21 if title == BASE else 1)
            for index in indices:
                self.assertIn(worked[title][index-1], pages[title])
            for index, src in enumerate(pages[title], 1):
                with self.subTest(title=title, listing=index):
                    self.check_listing(title, src)

    def check_listing(self, title, src):
        tree, _ = self.trees(src)
        starts = list(re.finditer(r"\b" + r"\s+".join(title.split()) + r"\b", src, re.I))
        self.assertTrue(starts)
        expected = []
        for i, (node, start) in enumerate(zip(tree.statements, starts, strict=True)):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, title.split())
            stop = starts[i+1].start() if i+1 < len(starts) else len(src)
            words = list(re.compile(r"\w+").finditer(src, start.end(), stop))
            self.assertEqual((node.start_offset, node.end_offset), (start.start(), words[-1].end()))
            for arg in node.arguments:
                word = words.pop(0)
                key = word[0].upper()
                if title == BASE and key in FLAGS | {"VIA"}:
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual(arg.kind, key)
                    count = 2 if key == "VIA" else 0
                    self.assertEqual(len(arg.arguments), count)
                    last = words[count-1] if count else word
                    self.assertEqual((arg.start_offset, arg.end_offset), (word.start(), last.end()))
                    for child in arg.arguments:
                        self.check_layer(child, words.pop(0), expected)
                else:
                    self.check_layer(arg, word, expected)
            self.assertFalse(words)
        self.check_diagnostics(src, expected)

    def check_layer(self, arg, word, expected):
        self.assertIsInstance(arg, ast.LayerRef)
        self.assertEqual(arg.name, word[0].upper())
        self.assertEqual((arg.start_offset, arg.end_offset), (word.start(), word.end()))
        expected.append(("semantic.reference.undefined", "error", word.start(), word.end()))
