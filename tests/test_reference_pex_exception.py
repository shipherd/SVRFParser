"""Verify complete PEX exception settings against the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexException(CrossParserChecks):
    def test_complete_settings(self):
        title = "PEX EXCEPTION SEVERITY"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        # Other blocks contain tool messages or incomplete fragments.
        listings = (1, 2, 3, 4, 5, 7, 9, 11, 13, 14, 17, 20, 23, 24, 26, 27, 29, 30, 32, 33, 34, 35, 37, 38, 39)
        for index in listings:
            with self.subTest(block=index):
                src = blocks[index-1]
                tokens = list(re.finditer(r"\S+", src))
                self.assertEqual(len(tokens), 5)
                self.assertEqual([t.group().upper() for t in tokens[:3]], title.split())
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                name, level = node.arguments
                self.assertIsInstance(name, ast.TraceName)
                self.assertIsInstance(level, ast.NumberLiteral)
                self.assertEqual(name.name, tokens[3].group())
                self.assertEqual(level.value, int(tokens[4].group()))
                for field, token in zip(node.arguments, tokens[3:], strict=True):
                    self.assertEqual((field.start_offset, field.end_offset), token.span())
                    self.assertEqual(field.source_text, token.group())
