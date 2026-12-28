"""Verify the complete external text property listings and their field locations."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TEXT = "LAYOUT PROPERTY TEXT"
OASIS = TEXT + " OASIS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutPropertyText(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={TEXT, OASIS}))
        for title, heads in ((TEXT, (TEXT, "TEXT LAYER")), (OASIS, (OASIS,))):
            with self.subTest(title=title, block=1):
                src, = pages[title]
                tree, _ = self.trees(src)
                self.check(src)
                rows = []
                for line in re.finditer(r"[^\r\n]+", src):
                    stop = line.start() + len(line[0].partition("//")[0])
                    tokens = list(re.compile(r"\S+").finditer(src, line.start(), stop))
                    if tokens:
                        rows.append(tokens)
                for node, head, row in zip(tree.statements, heads, rows, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertEqual([word[0].upper() for word in row[:-1]], node.keywords)
                    self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                    field, = node.arguments
                    token = row[-1]
                    self.assertEqual((field.start_offset, field.end_offset), token.span())
                    self.assertEqual(field.source_text, token[0])
                    if head == OASIS:
                        self.assertIsInstance(field, ast.TraceName)
                        self.assertEqual(field.name, token[0])
                    else:
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual(field.value, int(token[0]))
