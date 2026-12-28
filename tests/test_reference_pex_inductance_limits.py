"""Exercise complete, unmodified inductance limit listings when available."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductanceLimits(CrossParserChecks):
    def test_limits(self):
        counts = {"PEX INDUCTANCE MAX RETURNS": 1, "PEX INDUCTANCE MINLENGTH": 2, "PEX INDUCTANCE RANGE": 2}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=counts))
        for title, count in counts.items():
            self.assertEqual(len(pages[title]), count)
            for index, src in enumerate(pages[title], 1):
                with self.subTest(title=title, block=index):
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    words = list(re.finditer(r"\S+", src))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual(node.keywords, [w[0].upper() for w in words[:-1]])
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    field, = node.arguments
                    self.assertIsInstance(field, ast.NumberLiteral)
                    self.assertEqual(field.value, float(words[-1][0]))
                    self.assertEqual((field.start_offset, field.end_offset), words[-1].span())
