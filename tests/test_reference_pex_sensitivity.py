"""Check every complete sensitivity listing against its original operand spans."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexSensitivity(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX SENSITIVITY"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 4)
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                tokens = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
                self.assertEqual([m[0].upper() for m in tokens[:2]], node.keywords)
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                starts = [i for i, m in enumerate(tokens) if m[0].upper() in {"ON", "REFERENCE", "VARIATION"}]
                self.assertEqual(starts[0], 2)
                for option, i, j in zip(node.arguments, starts, [*starts[1:], len(tokens)], strict=True):
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, tokens[i][0].upper())
                    self.assertEqual((option.start_offset, option.end_offset), (tokens[i].start(), tokens[j-1].end()))
                    if option.kind == "ON":
                        self.assertEqual((option.arguments, j-i), ([], 1))
                        continue
                    selector, *fields = option.arguments
                    self.check_name(selector, tokens[i+1])
                    for field, k in zip(fields, range(i+2, j, 2), strict=True):
                        key, operand = tokens[k:k+2]
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual(field.kind, key[0].upper())
                        self.assertEqual((field.start_offset, field.end_offset), (key.start(), operand.end()))
                        value, = field.arguments
                        self.assertEqual((value.start_offset, value.end_offset), operand.span())
                        if field.kind == "NAME":
                            self.check_name(value, operand)
                        elif field.kind == "TYPE":
                            self.assertIsInstance(value, ast.GeometryOption)
                            self.assertEqual((value.kind, value.arguments), (operand[0].upper(), []))
                        else:
                            self.assertIn(field.kind, {"MASK", "DELTA", "PERCENT"})
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual((value.value, value.source_text), (float(operand[0]), operand[0]))

    def check_name(self, name, token):
        self.assertIsInstance(name, ast.TraceName)
        self.assertEqual((name.name, name.source_text), (token[0], token[0]))
        self.assertEqual((name.start_offset, name.end_offset), token.span())
