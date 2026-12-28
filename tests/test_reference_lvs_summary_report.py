"""Check the optional LVS summary deck. The PERC example is report output."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsSummaryReport(CrossParserChecks):
    def test_summary_listing(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        title = "LVS SUMMARY REPORT"
        src, = dict(reference_pages(root, titles={title}))[title]
        tree, _ = self.trees(src)
        self.check(src)
        db, report = tree.statements
        rows = [line.strip() for line in src.splitlines() if line.strip()]
        self.assertEqual(len(rows), 2)
        for node, row, head in zip((db, report), rows, ("MASK SVDB DIRECTORY", title), strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.source_text, row)
            words = list(re.finditer(r'"[^"]*"|\S+', row))
            self.assertEqual(node.keywords, head.split())
            self.assertEqual(node.keywords, [m[0].upper() for m in words[:3]])
            base = src.index(row)
            self.assertEqual((node.start_offset, node.end_offset), (base, base+len(row)))
            for field, match in zip(node.arguments, words[3:], strict=True):
                self.assertEqual(field.source_text, match[0])
                self.assertEqual((field.start_offset, field.end_offset), (base+match.start(), base+match.end()))
            name = node.arguments[0]
            self.assertIsInstance(name, ast.StringLiteral)
            self.assertEqual(name.value, words[3][0].strip('"'))
        _, flag = db.arguments
        self.assertIsInstance(flag, ast.GeometryOption)
        self.assertEqual((flag.kind, flag.arguments), ("QUERY", []))
        self.assertEqual(len(report.arguments), 1)
