"""Verify complete shorting decks from the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS SHORT EQUIVALENT NODES"
DECKS = {TITLE: (1, 3)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsShortEquivalent(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        for index in DECKS[TITLE]:
            with self.subTest(block=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                self.check(src)
                rows = list(re.finditer(r"^[ \t]*(LVS[ \t]+[^\r\n]*\S)", src, re.M | re.I))
                self.assertEqual(len(rows), 3)
                for node, row in zip(tree.statements, rows, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.start_offset, node.end_offset), row.span(1))
                short = tree.statements[0 if index == 1 else 2]
                self.assertEqual(short.keywords, TITLE.split())
                keys = ("NO",) if index == 1 else ("PARALLEL", "WITHIN TOLERANCE")
                self.assertEqual(tuple(a.kind for a in short.arguments), keys)
                match, = re.finditer(r"^[ \t]*" + re.escape(TITLE)
                                     + r"\s+(\w+)(?:\s+(WITHIN\s+TOLERANCE))?", src, re.M | re.I)
                for group, arg in enumerate(short.arguments, 1):
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual(arg.arguments, [])
                    self.assertEqual(arg.kind, " ".join(match[group].upper().split()))
                    self.assertEqual((arg.start_offset, arg.end_offset), match.span(group))
                others = [n for n in tree.statements if n is not short]
                for other in others:
                    self.assertEqual(other.keywords[:2], ["LVS", "REDUCE"])
                    if index == 1:
                        switch, = other.arguments
                        self.assertEqual(switch.kind, "YES")
                    else:
                        selector, mode, program = other.arguments
                        self.assertIsInstance(selector, ast.DeviceSelector)
                        self.assertEqual(mode.kind, "PARALLEL")
                        self.assertEqual(other.property_block.source_text, program)
                        control, = other.property_block.controls
                        self.assertEqual(control.kind, "TOLERANCE")
