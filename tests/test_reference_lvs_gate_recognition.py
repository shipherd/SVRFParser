"""Located operands in the optional gate recognition listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_HEAD = "LVS RECOGNIZE GATES"
DECKS = {_HEAD: (1, 2)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsGateRecognition(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[_HEAD]
        for index in DECKS[_HEAD]:
            with self.subTest(block=index):
                src = blocks[index - 1]
                tree, _ = self.trees(src)
                self.check(src)
                code = re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), src, flags=re.S)
                rows = [list(re.compile(r"\S+").finditer(code, *line.span()))
                        for line in re.finditer(r"[^\r\n]+", code) if line[0].strip()]
                heads = ["LVS POWER NAME", "LVS GROUND NAME", _HEAD]
                if index == 2:
                    heads.extend(["LVS CELL LIST", _HEAD])
                for node, row, head in zip(tree.statements, rows, heads, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                    self.assertTrue(node.keywords == [word[0].upper() for word in row[:3]])
                    self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                    self.assertIsNone(node.property_block)
                    if head == "LVS CELL LIST":
                        self.assertEqual(len(row), 5)
                        for field, word in zip(node.arguments, row[3:], strict=True):
                            self.name(field, word)
                    elif head == _HEAD:
                        mode, *options = node.arguments
                        self.assertIsInstance(mode, ast.GeometryOption)
                        self.assertEqual((mode.start_offset, mode.end_offset), row[3].span())
                        self.assertTrue(mode.kind == row[3][0].upper())
                        self.assertEqual(mode.arguments, [])
                        if node is tree.statements[2]:
                            self.assertEqual((len(row), options), (4, []))
                            continue
                        self.assertEqual(len(row), 7)
                        option, = options
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual(option.kind, "CELL LIST")
                        self.assertTrue(option.kind == " ".join(w[0].upper() for w in row[4:6]))
                        self.assertEqual((option.start_offset, option.end_offset), (row[4].start(), row[6].end()))
                        selector, = option.arguments
                        self.name(selector, row[6])
                        self.assertTrue(selector.name == tree.statements[3].arguments[0].name)
                    else:
                        self.assertEqual(len(row), 4)
                        supply, = node.arguments
                        self.name(supply, row[3])

    def name(self, field, word):
        self.assertIsInstance(field, ast.TraceName)
        self.assertEqual((field.start_offset, field.end_offset), word.span())
        self.assertTrue(field.name == field.source_text == word[0])
