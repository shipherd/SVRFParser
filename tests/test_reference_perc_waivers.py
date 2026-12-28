"""Check complete waiver example blocks from the optional SVRF manual."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePercWaivers(CrossParserChecks):
    def test_complete_waiver_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {"PERC WAIVER PATH", "PERC WAIVER COMMENT"}
        pages = dict(reference_pages(root, titles=titles))
        self.assertEqual(set(pages), titles)
        for title, blocks in pages.items():
            with self.subTest(title=title):
                src, = blocks
                tree, _ = self.trees(src)
                self.check(src)
                match, = re.finditer(r'(?im)^(' + title + r')\s+("[^"\r\n]*")', src)
                node = tree.statements[-1]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), match.span())
                field, = node.arguments
                self.assertIsInstance(field, ast.StringLiteral)
                self.assertEqual((field.start_offset, field.end_offset), match.span(2))
                self.assertTrue(field.value == match[2][1:-1], "Changed waiver string")
