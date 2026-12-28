"""Check complete driver tag listings against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX GENERATE DRIVER FILE TAG"
DRIVER = "PEX INDUCTANCE DRIVER FILE"
FIELDS = re.compile(r'"([^"]*)"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexDriverTags(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={TITLE}))
        for index, (src, count) in enumerate(zip(pages[TITLE], (4, 2), strict=True), 1):
            with self.subTest(index=index):
                tree, _ = self.trees(src)
                self.check(src)
                rows = [list(FIELDS.finditer(src, line.start(), line.end()))
                        for line in re.finditer(r"[^\r\n]+", src) if line[0].strip()]
                heads = (TITLE,) if index == 1 else (DRIVER, TITLE)
                for node, words, title in zip(tree.statements, rows, heads, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    fields = words[len(node.keywords):]
                    self.assertEqual(len(fields), count if title == TITLE else 1)
                    for arg, field in zip(node.arguments, fields, strict=True):
                        self.assertEqual((arg.start_offset, arg.end_offset), field.span())
                        if title == DRIVER:
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertTrue(arg.value == field[1])
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertTrue(arg.name == field[0])
