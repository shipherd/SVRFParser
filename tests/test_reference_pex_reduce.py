"""Check unmodified PEX reduction listings from the optional manual."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_RES = "PEX REDUCE MINRES"
_MUTUAL = "PEX REDUCE MINMUTUAL"
_WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexReduce(CrossParserChecks):
    def test_complete_listings(self):
        counts = {_RES: (1, 1, 1, 2, 1), _MUTUAL: (1,)}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=counts))
        for title, sizes in counts.items():
            for index, (src, size) in enumerate(zip(pages[title], sizes, strict=True), 1):
                with self.subTest(title=title, block=index):
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual(len(tree.statements), size)
                    rows = re.finditer(r"[^\r\n]+", src)
                    for node, row in zip(tree.statements, rows, strict=True):
                        words = list(_WORD.finditer(src, *row.span()))
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                        self.assertEqual(node.keywords, title.split())
                        self.assertEqual(node.keywords, [w[0].upper() for w in words[:3]])
                        for i, (arg, word) in enumerate(zip(node.arguments, words[3:], strict=True)):
                            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                            if i == (1 if title == _RES else 0):
                                self.assertIsInstance(arg, ast.NumberLiteral)
                                self.assertEqual(arg.value, float(word[0]))
                            else:
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
