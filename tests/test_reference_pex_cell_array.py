"""Check complete fieldsolver array listings from an external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX FIELDSOLVER CELL_ARRAY"
_ROW = re.compile(r"(?im)^[ \t]*(PEX\b[^\r\n]*\S)[ \t]*\r?$")
_WORD = re.compile(r"\S+")
_ARITY = {"BY_EXTENT": 2, "BY_ENCLOSURE": 2, "GROUND": 1}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceCellArrayTests(CrossParserChecks):
    def check_row(self, node, row):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset), row.span(1))
        tokens = list(_WORD.finditer(row.string, *row.span(1)))
        self.assertEqual([word[0].upper() for word in tokens[:3]], node.keywords)
        index = 3
        for option in node.arguments:
            key = tokens[index]
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, key[0].upper())
            count = _ARITY.get(option.kind, 0)
            self.assertEqual(len(option.arguments), count)
            self.assertEqual((option.start_offset, option.end_offset), (key.start(), tokens[index+count].end()))
            for value in option.arguments:
                index += 1
                number = tokens[index]
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.start_offset, value.end_offset), number.span())
                self.assertEqual(value.value, float(number[0]))
            index += 1
        self.assertEqual(index, len(tokens))

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={HEAD}))[HEAD]
        self.assertEqual(len(blocks), 11)
        # Block 10 needs external layout extents to reproduce the extraction errors in 11.
        for index, src in enumerate(blocks[:10], 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                if index != 10:
                    self.check(src)
                axes = ["X", "Y"] if index <= 6 else ["X"] if index == 7 else ["X", "Y", "Z"]
                self.assertEqual([node.arguments[0].kind for node in tree.statements], axes)
                for node, row in zip(tree.statements, _ROW.finditer(src), strict=True):
                    self.check_row(node, row)
                    flags = [option.kind for option in node.arguments[1:]]
                    if index <= 6:
                        self.assertIn(flags[0], {"REFLECTIVE", "PERIODIC"})
                        opened = index == 6 and node.arguments[0].kind == "X"
                        self.assertEqual(len(flags), 1 + int(index > 1) + int(opened))
                        if index > 1:
                            self.assertIn(flags[1], {"BY_EXTENT", "BY_ENCLOSURE"})
                        if len(flags) == 3:
                            self.assertEqual(flags[2], "OPEN_BOUNDARY")
                    else:
                        self.assertCountEqual(flags[::2], ["POSITIVE", "NEGATIVE"])
                        modes = ["REFLECTIVE", "PERIODIC"] if index == 7 else ["GROUND", "GROUND"]
                        self.assertCountEqual(flags[1::2], modes)
