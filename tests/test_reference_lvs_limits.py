"""Check the external worked listings without embedding reference text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsLimitsTests(CrossParserChecks):
    def test_limit_listings(self):
        titles = {"LVS PROPERTY RESOLUTION MAXIMUM", "LVS SIGNATURE MAXIMUM"}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))
        self.assertEqual(set(pages), titles)
        for title in titles:
            with self.subTest(title=title, block=1):
                src, = pages[title]
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                words = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual(node.keywords, [w[0].upper() for w in words[:-1]])
                self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                field, = node.arguments
                self.assertIsInstance(field, ast.NumberLiteral)
                self.assertEqual((field.value, field.source_text), (int(words[-1][0]), words[-1][0]))
                self.assertEqual((field.start_offset, field.end_offset), words[-1].span())
