"""Verify resistance exclusions directly against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


IGNORE = "PEX IGNORE RESISTANCE"
DEVICE = IGNORE + " DEVICE"
DECKS = {IGNORE: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10), DEVICE: (1, 2, 3)}
VALIDATE = {IGNORE: (3, 5)}
_KEYS = {"VIA", "VIANAME", "EXCEPT", "CELL", "CELL_LIST"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexIgnoreResistanceTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            pattern = re.compile(r"\b" + r"\s+".join(title.split()) + r"\b", re.I)
            blocks = pages[title]
            self.assertEqual(tuple(i for i, b in enumerate(blocks, 1) if pattern.search(b)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index - 1]
                    tree, _ = self.trees(src)
                    *other, node = tree.statements
                    self.assertEqual(len(other), 2 if title == DEVICE and index == 3 else 0)
                    for statement in other:
                        self.assertEqual(statement.keywords, ["LAYOUT", "CELL", "LIST"])
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    match = pattern.search(src)
                    fields = list(re.compile(r'"[^"]*"|\S+').finditer(src, match.end()))
                    self.assertEqual((node.start_offset, node.end_offset), (match.start(), fields[-1].end()))
                    missing = []
                    for arg in node.arguments:
                        self.check_field(arg, fields, missing)
                    self.assertFalse(fields)
                    if index in VALIDATE.get(title, ()):
                        self.assertFalse(missing)
                        self.check(src)
                    else:
                        self.assertTrue(missing)
                        self.check_diagnostics(src, missing)

    def check_field(self, arg, fields, missing):
        word = fields.pop(0)
        key = word[0].upper()
        if key not in _KEYS:
            self.assertIsInstance(arg, ast.LayerRef)
            self.assertEqual(arg.name, key)
            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
            missing.append(("semantic.reference.undefined", "error", *word.span()))
            return
        self.assertIsInstance(arg, ast.GeometryOption)
        self.assertEqual((arg.kind, arg.start_offset), (key, word.start()))
        if key == "EXCEPT":
            self.assertEqual(arg.arguments, [])
            self.assertEqual(arg.end_offset, word.end())
            return
        if key == "VIA":
            filtered = len(fields) > 2 and fields[2][0].upper() == "VIANAME"
            self.assertEqual(len(arg.arguments), 2 + int(filtered))
            for child in arg.arguments:
                self.check_field(child, fields, missing)
        else:
            names = []
            while fields and fields[0][0].upper() not in _KEYS:
                names.append(fields.pop(0))
            self.assertTrue(names)
            for child, token in zip(arg.arguments, names, strict=True):
                self.assertEqual((child.start_offset, child.end_offset), token.span())
                if token[0].startswith('"'):
                    self.assertIsInstance(child, ast.StringLiteral)
                    self.assertEqual(child.value, token[0][1:-1])
                else:
                    self.assertIsInstance(child, ast.LayerRef if key == "CELL_LIST" else ast.TraceName)
                    self.assertEqual(child.name, token[0])
        self.assertEqual(arg.end_offset, arg.arguments[-1].end_offset)
