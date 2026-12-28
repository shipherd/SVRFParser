"""Verify the complete net selection listings in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexExtractExcludeTests(CrossParserChecks):
    def test_complete_listings(self):
        self.check_listings("PEX EXTRACT EXCLUDE", (1, 2, 3), 3)
        self.check_listings("PEX EXTRACT INCLUDE", (1, 2, 4), 5)

    def check_listings(self, title, indices, total):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), total)
        for index in indices:
            src = blocks[index-1]
            with self.subTest(topic=title, block=index):
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                tokens = list(re.finditer(r"\S+", src))
                recursive = title.endswith("INCLUDE") and index == 2
                self.assertEqual(len(tokens), 7 if recursive else 5)
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual(node.keywords, [t[0].upper() for t in tokens[:3]])
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                for arg, token in zip(node.arguments, tokens[3:], strict=True):
                    self.assertEqual((arg.start_offset, arg.end_offset), token.span())
                    self.assertEqual(arg.source_text, token[0])
                if index == 1:
                    for net in node.arguments:
                        self.assertIsInstance(net, ast.TraceName)
                        self.assertEqual(net.name, net.source_text)
                elif recursive:
                    first, second, left, right = node.arguments
                    self.assertEqual([first.kind, second.kind], ["SOURCENAMES", "RECURSIVE"])
                    for net in (left, right):
                        self.assertIsInstance(net, ast.StringLiteral)
                        self.assertEqual(net.value, net.source_text[1:-1])
                        self.assertIn("?", net.value)
                else:
                    selector, net = node.arguments
                    self.assertIsInstance(selector, ast.GeometryOption)
                    self.assertEqual((selector.kind, selector.arguments), ("SOURCENAMES", []))
                    self.assertEqual(selector.kind, tokens[3][0].upper())
                    self.assertIsInstance(net, ast.StringLiteral)
                    self.assertEqual(net.value, tokens[4][0][1:-1])
                    self.assertIn("?" if index == 2 else "/", net.value)
