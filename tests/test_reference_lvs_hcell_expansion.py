"""Check original hierarchy expansion listings only when the reference is available."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS AUTO EXPAND HCELLS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsHcellExpansion(CrossParserChecks):
    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 4)
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                words = list(re.finditer(r"\S+", src))
                self.assertEqual(node.keywords, TITLE.split()[:3])
                self.assertEqual([w[0].upper() for w in words[:3]], node.keywords)
                self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                marker, choice, *options = node.arguments
                self.assertIn(marker.kind, {"HCELL", "HCELLS"})
                self.check_field(marker, words[3])
                self.check_field(choice, words[4])
                if len(words) == 5:
                    self.assertEqual(options, [])
                else:
                    clause, = options
                    self.assertEqual(clause.kind, "REPORT")
                    self.assertEqual(clause.kind, words[5][0].upper())
                    self.assertEqual((clause.start_offset, clause.end_offset), (words[5].start(), words[-1].end()))
                    report_choice, = clause.arguments
                    self.check_field(report_choice, words[6])

    def check_field(self, field, word):
        self.assertEqual((field.start_offset, field.end_offset), word.span())
        if word[0].isalpha():
            self.assertIsInstance(field, ast.GeometryOption)
            self.assertEqual((field.kind, field.arguments), (word[0].upper(), []))
        else:
            self.assertIsInstance(field, ast.NumberLiteral)
            self.assertEqual(field.value, float(word[0]))
