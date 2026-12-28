"""Check the standalone HCELL report statement, not its output listing."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, lvs_hcell_report
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, VALIDATE, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsHcellReport(CrossParserChecks):
    def test_complete_block(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        title = "LVS HCELL REPORT"
        self.assertEqual(DECKS[title], (1,))
        self.assertEqual(VALIDATE[title], (1,))
        src, _ = dict(reference_pages(root, titles={title}))[title]
        match = re.fullmatch(r'\s*(?P<row>(?P<head>LVS\s+HCELL\s+REPORT)\s+(?P<path>"[^"]+"))\s*', src, re.I)
        self.assertIsNotNone(match)
        tree, _ = self.trees(src)
        self.check(src)
        self.check(src, strict=False)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, match["head"].upper().split())
        self.assertIsNone(node.property_block)
        name, = node.arguments
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertEqual(name.value, match["path"][1:-1])
        self.assertEqual(list(lvs_hcell_report.fields(node)), [("literal", name)])
        for field, label in ((node, "row"), (name, "path")):
            self.assertEqual((field.start_offset, field.end_offset), match.span(label))
            self.assertEqual(field.source_text, match[label])
            for pos, line, col in ((match.start(label), field.line, field.col),
                                   (match.end(label), field.end_line, field.end_col)):
                self.assertEqual((line, col), (1+src.count("\n", 0, pos), pos-src.rfind("\n", 0, pos)))
