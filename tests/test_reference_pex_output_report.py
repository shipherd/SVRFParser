"""Verify the standalone report listing directly against the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX REPORT"
DECKS = {HEAD: (1,)}
VALIDATE = {HEAD: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexOutputReport(CrossParserChecks):
    def test_report_and_primary(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        block, = pages[HEAD]
        fields = re.fullmatch(r'\s*(SOURCE\s+PRIMARY\s+"([^"]+)")\s+(PEX\s+REPORT\s+(\S+)\s+(SOURCENAMES))\s*',
                              block, re.IGNORECASE)
        self.assertIsNotNone(fields)
        tree, _ = self.trees(block)
        self.check(block)
        primary, report = tree.statements
        self.assertEqual(primary.keywords, ["SOURCE", "PRIMARY"])
        self.assertEqual((primary.start_offset, primary.end_offset), fields.span(1))
        cell, = primary.arguments
        self.assertIsInstance(cell, ast.StringLiteral)
        self.assertTrue(cell.value == fields[2])
        self.assertEqual((cell.start_offset, cell.end_offset), (fields.start(2) - 1, fields.end(2) + 1))
        self.assertEqual(report.keywords, HEAD.split())
        self.assertEqual((report.start_offset, report.end_offset), fields.span(3))
        filename, selector = report.arguments
        self.assertIsInstance(filename, ast.TraceName)
        self.assertTrue(filename.name == fields[4])
        self.assertEqual((filename.start_offset, filename.end_offset), fields.span(4))
        self.assertIsInstance(selector, ast.GeometryOption)
        self.assertEqual((selector.kind, selector.arguments), ("SOURCENAMES", []))
        self.assertEqual((selector.start_offset, selector.end_offset), fields.span(5))
