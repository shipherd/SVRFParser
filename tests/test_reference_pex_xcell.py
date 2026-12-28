"""Check complete XCELL statements in the optional reference's description sections."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX XCELL"
# These are all-pre indices. The page has no marked Examples blocks.
LISTINGS = {1: 4, 3: 1, 4: 1, 6: 2, 8: 1, 10: 1, 14: 3, 17: 1, 18: 1, 19: 1, 20: 1, 21: 1}
_TOKEN = re.compile(r'"[^"]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexXcellTests(CrossParserChecks):
    def assert_literal(self, field, token):
        self.assertEqual((field.start_offset, field.end_offset), token.span())
        self.assertEqual(field.source_text, token[0])
        if token[0].startswith('"'):
            self.assertIsInstance(field, ast.StringLiteral)
            self.assertEqual(field.value, token[0][1:-1])
        else:
            self.assertIsInstance(field, ast.TraceName)
            self.assertEqual(field.name, token[0])

    def test_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}, all_pre=True))[TITLE]
        for index, count in LISTINGS.items():
            with self.subTest(index=index):
                src = blocks[index - 1]
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), count)
                rows = list(re.finditer(r"(?im)^[ \t]*pex[ \t]+xcell\b[^\r\n]*", src))
                self.assertEqual(len(rows), count)
                diagnostics = []
                for node, row in zip(tree.statements, rows, strict=True):
                    tokens = list(_TOKEN.finditer(src, *row.span()))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    selector, *options = node.arguments
                    pos = 3
                    if index in {8, 10}:
                        self.assertIsInstance(selector, ast.GeometryOption)
                        self.assertEqual(selector.kind, "LIST")
                        pos += 3 if index == 8 else 1
                        self.assertEqual((selector.start_offset, selector.end_offset),
                                         (tokens[2].start(), tokens[pos-1].end()))
                        for field, token in zip(selector.arguments, tokens[3:pos], strict=True):
                            self.assert_literal(field, token)
                    else:
                        self.assert_literal(selector, tokens[2])
                    for option in options:
                        self.assertIsInstance(option, ast.GeometryOption)
                        key = tokens[pos]
                        self.assertEqual(option.kind, key[0].upper())
                        pos += 1
                        if option.kind in {"DEVICELAYER", "GDS", "MAP", "BUSDELIM"}:
                            value, = option.arguments
                            token = tokens[pos]
                            pos += 1
                            if option.kind == "DEVICELAYER":
                                self.assertIsInstance(value, ast.LayerRef)
                                self.assertEqual((value.name, value.source_text), (token[0].upper(), token[0]))
                                self.assertEqual((value.start_offset, value.end_offset), token.span())
                                diagnostics.append(("semantic.reference.undefined", "error", *token.span()))
                            else:
                                self.assert_literal(value, token)
                        else:
                            self.assertEqual(option.arguments, [])
                        self.assertEqual((option.start_offset, option.end_offset),
                                         (key.start(), tokens[pos-1].end()))
                    self.assertEqual(pos, len(tokens))
                self.assertEqual(len(diagnostics), 2 if index == 6 else 0)
                self.check_diagnostics(src, diagnostics)
