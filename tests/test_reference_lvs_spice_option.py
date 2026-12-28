"""Check the complete SPICE option listing from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS SPICE OPTION"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceSpiceOption(CrossParserChecks):
    def test_worked_listing(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={TITLE})
        src, = blocks
        row, = re.finditer(r"(?im)^[ \t]*(LVS[ \t]+SPICE[ \t]+OPTION)[ \t]+([FSX])[ \t]+([FSX])[ \t]*\r?$", src)
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, TITLE.split())
        self.assertEqual((node.start_offset, node.end_offset), (row.start(1), row.end(3)))
        for field, index in zip(node.arguments, (2, 3), strict=True):
            self.assertIsInstance(field, ast.GeometryOption)
            self.assertEqual((field.kind, field.arguments), (row[index].upper(), []))
            self.assertTrue(field.source_text == row[index])
            self.assertEqual((field.start_offset, field.end_offset), row.span(index))
