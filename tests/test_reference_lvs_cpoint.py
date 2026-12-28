"""Verify unmodified worked listings from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


PAIR = "LVS CPOINT"
RELAX = "LVS RELAX INITIAL CPOINTS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsCpoint(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={PAIR, RELAX}))

    def test_net_pairs(self):
        src, = self.pages[PAIR]
        tree, _ = self.trees(src)
        self.check(src)
        rows = list(re.finditer(r'(?im)^\s*?(LVS[ \t]+CPOINT[ \t]+("[^"\r\n]*")[ \t]+("[^"\r\n]*"))', src))
        self.assertEqual(len(rows), 4)
        for node, row in zip(tree.statements, rows, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, PAIR.split())
            self.assertEqual((node.start_offset, node.end_offset), row.span(1))
            for field, group in zip(node.arguments, (2, 3), strict=True):
                self.assertIsInstance(field, ast.StringLiteral)
                self.assertEqual(field.value, row[group][1:-1])
                self.assertEqual((field.start_offset, field.end_offset), row.span(group))

    def test_relaxation(self):
        src, = self.pages[RELAX]
        tree, _ = self.trees(src)
        self.check(src)
        power, ground, node = tree.statements
        self.assertEqual(power.keywords, ["LVS", "POWER", "NAME"])
        self.assertEqual(ground.keywords, ["LVS", "GROUND", "NAME"])
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, RELAX.split())
        option, = node.arguments
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.arguments), ("SELECT", []))
        row = re.search(r"(?im)^\s*?(LVS[ \t]+RELAX[ \t]+INITIAL[ \t]+CPOINTS[ \t]+(SELECT))\b", src)
        self.assertIsNotNone(row)
        self.assertEqual((node.start_offset, node.end_offset), row.span(1))
        self.assertEqual((option.start_offset, option.end_offset), row.span(2))
