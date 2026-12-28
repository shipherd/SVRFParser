"""Check the complete report-path and duplicate-cell listings in the reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_REPORTS = ("LVS WRITE SOURCE NETLIST", "LVS WRITE INJECTED SOURCE NETLIST", "PEX REPORT FS3")
_DUPLICATE = "LAYOUT ALLOW DUPLICATE CELL"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceQuotedDirectives(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={*_REPORTS, _DUPLICATE}))

    def test_report_paths(self):
        for title in _REPORTS:
            with self.subTest(title=title):
                src = self.pages[title][0]
                tree, _ = self.trees(src)
                self.check(src)
                match = re.search(rf'(?im)^{title}[ \t]+("[^"\r\n]+")', src)
                self.assertIsNotNone(match)
                node, = (s for s in tree.statements if s.start_offset == match.start())
                self.assertEqual(node.keywords + node.arguments[:-1], title.split())
                self.assertIsInstance(node.arguments[-1], QuotedScalar)
                self.assertEqual(node.arguments[-1], match[1][1:-1])
                field = node.argument_site(-1)
                self.assertEqual((field.start_offset, field.end_offset), match.span(1))

    def test_duplicate_cell_choices(self):
        for index, choice in enumerate(("NO", "YES"), 1):
            with self.subTest(index=index):
                src = self.pages[_DUPLICATE][index - 1]
                tree, _ = self.trees(src)
                self.check(src)
                match = re.search(rf"(?im)^{_DUPLICATE}[ \t]+{choice}\b", src)
                self.assertIsNotNone(match)
                node, = (s for s in tree.statements if s.start_offset == match.start())
                self.assertEqual(node.keywords + node.arguments, [*_DUPLICATE.split(), choice])
                self.assertEqual(node.end_offset, match.end())
