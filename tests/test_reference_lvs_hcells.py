"""Check complete hcell listings against their original source positions."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


EXCLUDE = "LVS EXCLUDE HCELL"
FLATTEN = "LVS FLATTEN INSIDE CELL"
DECKS = {EXCLUDE: (1, 3), FLATTEN: (1, 2, 3, 4)}
VALIDATE = DECKS
_FIELD = re.compile(r'"[^"]*"|\S+')
_FLATTEN_FIELDS = {1: ((), 2), 2: (("SOURCE",), 2), 3: (("YES",), 0), 4: (("YES", "LAYOUT"), 0)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsHcellsTests(CrossParserChecks):
    def location(self, node, src, line, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, src[start:end])
        row = src.count("\n", 0, line.start()) + 1
        self.assertEqual((node.line, node.col, node.end_line, node.end_col),
                         (row, start-line.start()+1, row, end-line.start()+1))

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual({k: len(v) for k, v in pages.items()}, {EXCLUDE: 3, FLATTEN: 4})
        for title, indices in DECKS.items():
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    lines = list(re.finditer(r"[^\r\n]+", src))
                    paired = title == FLATTEN and index in (3, 4)
                    self.assertEqual(len(lines), 2 if paired else 1)
                    for j, (node, line) in enumerate(zip(tree.statements, lines, strict=True)):
                        stop = line.start() + len(line[0].partition("//")[0])
                        words = list(_FIELD.finditer(src, line.start(), stop))
                        companion = paired and j == 0
                        keys = (FLATTEN.split()[1:] if companion else title.split())
                        self.assertEqual([w[0].upper() for w in words[:len(keys)]], keys)
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, keys)
                        self.assertIsNone(node.property_block)
                        self.location(node, src, line, words[0].start(), words[-1].end())
                        fields = words[len(keys):]
                        if companion:
                            self.assertEqual(len(fields), 2)
                            self.assertEqual(node.arguments, [w[0] for w in fields])
                            continue
                        options, names = ((), 1) if title == EXCLUDE else _FLATTEN_FIELDS[index]
                        self.assertEqual(len(fields), len(options) + names)
                        for k, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
                            self.location(arg, src, line, *word.span())
                            if k < len(options):
                                self.assertEqual(word[0].upper(), options[k])
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (options[k], []))
                            elif title == EXCLUDE:
                                self.assertIsInstance(arg, ast.StringLiteral)
                                self.assertEqual(word[0], '"' + arg.value + '"')
                                self.assertEqual("*" in arg.value, index == 3)
                            else:
                                self.assertIsInstance(arg, ast.TraceName)
                                self.assertEqual(arg.name, word[0])
