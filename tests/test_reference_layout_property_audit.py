"""Check the external layout property audit listing without shipping its text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LAYOUT PROPERTY AUDIT"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutPropertyAudit(CrossParserChecks):
    def test_complete_listing(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={TITLE}))[TITLE]
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual(len(tree.statements), 4)
        self.assertTrue(all(isinstance(n, ast.Directive) for n in tree.statements))
        audit, = [n for n in tree.statements if n.keywords == TITLE.split()]
        self.assertIs(audit, tree.statements[-1])
        row = re.search(r'(?im)^([ \t]*)(LAYOUT\s+PROPERTY\s+AUDIT)\s+(\w+)\s+("[^"\r\n]*")\s*$', src)
        self.assertIsNotNone(row)
        self.assertEqual((audit.start_offset, audit.end_offset), (row.start(2), row.end(4)))
        name, value = audit.arguments
        self.assertIsInstance(name, ast.TraceName)
        self.assertIsInstance(value, ast.StringLiteral)
        self.assertEqual((name.name, value.value), (row[3], row[4][1:-1]))
        for i, field in enumerate((name, value), 3):
            self.assertEqual(field.source_text, row[i])
            self.assertEqual((field.start_offset, field.end_offset), row.span(i))
