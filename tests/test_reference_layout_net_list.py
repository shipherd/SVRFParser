"""Check layout net list structure and diagnostics against the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TITLE = "LAYOUT NET LIST"
_ROW = re.compile(r'(?im)^[ \t]*(LAYOUT[ \t]+NET[ \t]+LIST)[ \t]+(\w+)((?:[ \t]+"[^"\r\n]+")+)'
                  r'[ \t]*(?://[^\r\n]*)?\r?$')
_PATTERN = re.compile(r'"([^"]+)"')
_CODE = "semantic.net_list."


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutNetList(CrossParserChecks):
    def listings(self, *, all_pre=False):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={_TITLE}, all_pre=all_pre)
        return blocks

    def check_listing(self, src, counts):
        # Work in the original buffer so leading comments and embedded regex
        # delimiters cannot silently change the offsets or field ownership.
        tree, _ = self.trees(src)
        rows = list(_ROW.finditer(src))
        self.assertEqual(len(rows), len(counts))
        for row, node, count in zip(rows, tree.statements, counts, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, _TITLE.split())
            self.assertEqual((node.start_offset, node.end_offset), (row.start(1), row.end(3)))
            self.assertTrue(node.source_text == src[row.start(1):row.end(3)])
            name, *patterns = node.arguments
            self.assertIsInstance(name, ast.TraceName)
            self.assertTrue(name.name == row[2])
            self.assertEqual((name.start_offset, name.end_offset), row.span(2))
            expected = list(_PATTERN.finditer(src, *row.span(3)))
            self.assertEqual(len(expected), count)
            for arg, match in zip(patterns, expected, strict=True):
                self.assertIsInstance(arg, ast.StringLiteral)
                self.assertTrue(arg.value == match[1] and arg.source_text == match[0])
                self.assertEqual((arg.start_offset, arg.end_offset), match.span())
        return rows

    def test_four_marked_listings(self):
        blocks = self.listings()
        counts = (2, 1, 2, 2)
        self.assertEqual(len(blocks), len(counts))
        for index, (src, count) in enumerate(zip(blocks, counts, strict=True), 1):
            with self.subTest(block=index):
                row, = self.check_listing(src, (count,))
                patterns = list(_PATTERN.finditer(src, *row.span(3)))
                if index <= 2:
                    self.check(src)
                else:
                    ref = patterns[-1]
                    self.assertTrue(ref[1].startswith("!&"))
                    self.check_diagnostics(src, [(_CODE + "unknown_net_list", "error", *ref.span())])

        combined = "\n".join(blocks)
        rows = self.check_listing(combined, counts)
        for row in rows[2:]:
            ref = list(_PATTERN.finditer(combined, *row.span(3)))[-1]
            self.assertTrue(ref[1][2:].upper() == rows[1][2].upper())
        self.check(combined)
        self.check("\n".join(reversed(blocks)))

    def test_description_and_usage_notes(self):
        blocks = self.listings(all_pre=True)
        self.assertTrue(blocks[4:] == self.listings())
        for index, counts in enumerate(((1,), (1, 1), (1, 2), (4,))):
            with self.subTest(block=index + 1):
                src = blocks[index]
                rows = self.check_listing(src, counts)
                if index < 2:
                    self.check_diagnostics(src, [(_CODE + "cycle", "error", *_PATTERN.search(src, *row.span(3)).span())
                                                 for row in rows])
                elif index == 2:
                    first = _PATTERN.search(src, *rows[0].span(3))
                    self.check_diagnostics(src, [(_CODE + "first_exclusive", "error", *first.span())])
                else:
                    self.check(src)
