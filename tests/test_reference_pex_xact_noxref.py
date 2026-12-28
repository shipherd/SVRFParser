"""Check replacement fields by position in complete optional reference listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexXactNoxrefTests(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX XACT NOXREF"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        for index, positions in ((2, (3,)), (4, (3,)), (6, (3, 5)), (8, (3, 5)), (11, (3,))):
            with self.subTest(index=index):
                src = blocks[index - 1]
                tokens = list(re.finditer(r"\S+", src))
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                for option, pos in zip(node.arguments, positions, strict=True):
                    key = tokens[pos]
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.start_offset), (key[0].upper(), key.start()))
                    if index == 11:
                        self.assertEqual((option.arguments, option.end_offset), ([], key.end()))
                        continue
                    value, = option.arguments
                    raw = tokens[pos + 1]
                    self.assertEqual(option.end_offset, raw.end())
                    self.assertEqual((value.start_offset, value.end_offset), raw.span())
                    self.assertEqual(value.source_text, raw[0])
                    if index == 8:
                        self.assertIsInstance(value, ast.GeometryOption)
                        self.assertEqual((value.kind, value.arguments), (raw[0].upper(), []))
                    else:
                        self.assertIsInstance(value, ast.TraceName)
                        self.assertEqual(value.name, raw[0])
