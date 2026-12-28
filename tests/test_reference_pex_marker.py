"""Check marker settings in complete worked listings by source position."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX MARKER"
DECKS = {TITLE: (1, 2, 3, 4)}
VALIDATE = DECKS
_TOKEN = re.compile(r"\w+|\(\w+\)")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexMarker(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(len(blocks), len(DECKS[TITLE]))
        for index in DECKS[TITLE]:
            with self.subTest(index=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                self.check(src)
                lines = list(re.finditer(r"[^\r\n]+", src))
                self.assertEqual(len(lines), (2, 3, 7, 1)[index-1])
                for i, (node, line) in enumerate(zip(tree.statements, lines, strict=True)):
                    tokens = list(_TOKEN.finditer(src, *line.span()))
                    self.assertEqual("".join(w[0] for w in tokens), "".join(line[0].split()))
                    marker = i < (1, 1, 3, 1)[index-1]
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split() if marker else ["PEX", "MAP"])
                    self.assertEqual(node.keywords, [w[0].upper() for w in tokens[:2]])
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    if marker:
                        self.assertEqual(len(node.arguments), 1 if index == 4 else 2)
                    for j, (arg, word) in enumerate(zip(node.arguments, tokens[2:], strict=True)):
                        self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                        if marker and j == len(node.arguments)-1:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
                        elif j == 0:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, word[0])
                        elif word[0].startswith("("):
                            self.assertIsInstance(arg, ast.PercGroup)
                            item, = arg.items
                            self.assertEqual((item.start_offset, item.end_offset), (word.start()+1, word.end()-1))
                            inner = word[0][1:-1]
                            expected = ast.NumberLiteral(int(inner)) if inner.isdecimal() else ast.TraceName(inner)
                            self.assertTrue(item.structurally_equal(expected))
                        else:
                            self.assertIsInstance(arg, ast.LayerRef)
                            self.assertEqual(arg.name, word[0].upper())
