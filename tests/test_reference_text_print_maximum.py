"""Verify complete local listings without embedding their contents."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "TEXT PRINT MAXIMUM"
DECKS = {TITLE: (1, 2, 3)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceTextPrintMaximum(CrossParserChecks):
    def assert_span(self, node, src, start, end):
        def location(pos):
            return src.count("\n", 0, pos) + 1, pos - src.rfind("\n", 0, pos)

        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual((node.line, node.col), location(start))
        self.assertEqual((node.end_line, node.end_col), location(end))
        self.assertEqual(node.source_text, src[start:end])

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(tuple(range(1, len(blocks)+1)), DECKS[TITLE])
        for index in DECKS[TITLE]:
            with self.subTest(index=index):
                src = blocks[index-1]
                tokens = list(re.finditer(r'"[^"]*"|\S+', src))
                tree, _ = self.trees(src)
                self.check_diagnostics(src, [])
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, TITLE.split())
                self.assertEqual(node.keywords, [t[0].upper() for t in tokens[:3]])
                self.assert_span(node, src, tokens[0].start(), tokens[-1].end())
                limit, *options = node.arguments
                self.assertIsInstance(limit, ast.NumberLiteral)
                self.assertEqual(limit.value, int(tokens[3][0]))
                self.assert_span(limit, src, *tokens[3].span())
                self.assertEqual(len(options), index-1)
                pos = 4
                for option in options:
                    word, name = tokens[pos:pos+2]
                    pos += 2
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, "OVERFLOW")
                    self.assertEqual(option.kind, word[0].upper())
                    file, *flags = option.arguments
                    self.assertIsInstance(file, ast.StringLiteral)
                    self.assertRegex(name[0], r'^"[^"]+"$')
                    self.assertEqual(file.value, name[0][1:-1])
                    self.assert_span(file, src, *name.span())
                    if pos < len(tokens) and tokens[pos][0].upper() != "OVERFLOW":
                        flag, = flags
                        self.assertIsInstance(flag, ast.GeometryOption)
                        self.assertEqual((flag.kind, flag.arguments), (tokens[pos][0].upper(), []))
                        self.assertIn(flag.kind, {"ALL", "PRIMARY_ONLY", "HCELL_ONLY"})
                        self.assert_span(flag, src, *tokens[pos].span())
                        pos += 1
                    else:
                        self.assertEqual(flags, [])
                    self.assert_span(option, src, word.start(), tokens[pos-1].end())
                self.assertEqual(pos, len(tokens))
