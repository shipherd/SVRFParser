"""Check complete layout-netlist output listings against the local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsLayoutOutput(CrossParserChecks):
    def test_output_path_and_statement_spans(self):
        titles = ("LVS WRITE LAYOUT NETLIST", "LVS WRITE INJECTED LAYOUT NETLIST")
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))
        for title in titles:
            with self.subTest(title=title):
                src, = pages[title]
                tree, _ = self.trees(src)
                self.check(src)
                match = re.search(rf'(?im)^{title}[ \t]+("[^"\r\n]+")', src)
                self.assertIsNotNone(match)
                node, = (s for s in tree.statements if s.start_offset == match.start())
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), match.span())
                path, = node.arguments
                self.assertIsInstance(path, QuotedScalar)
                self.assertEqual(path, match[1][1:-1])
                site = node.argument_site(0)
                self.assertEqual((site.start_offset, site.end_offset), match.span(1))
