"""Verify the complete DFM TRANSFORM reference blocks at their original offsets."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


OP = "DFM TRANSFORM"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class TransformReference(CrossParserChecks):
    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={OP})
        kinds = (["FLIPX"], ["ROTATION", "CENTER"], ["ROTATION", "INPLACE"])
        self.assertEqual(len(blocks), len(kinds))
        for index, (src, expected) in enumerate(zip(blocks, kinds, strict=True), 1):
            with self.subTest(index=index):
                head = re.search(r"(?i)\bDFM\s+TRANSFORM\s+(\w+)", src)
                self.assertIsNotNone(head)
                end = len(src.partition("//")[0].rstrip())
                tree, _ = self.trees(src)
                assignment, = tree.statements
                op = assignment.expression
                self.assertEqual((op.op, op.start_offset, op.end_offset, op.constraints), (OP, head.start(), end, []))
                layer, = op.operands
                self.assertEqual((layer.start_offset, layer.end_offset), head.span(1))
                self.assertTrue(layer.name == head[1].upper())
                options = [n for n in op.walk() if isinstance(n, ast.GeometryOption)]
                self.assertEqual([n.kind for n in options], expected)
                for option in options:
                    start = src.upper().index(option.kind, head.end(), end)
                    stop = option.arguments[-1].end_offset if option.arguments else start + len(option.kind)
                    self.assertEqual((option.start_offset, option.end_offset), (start, stop))
                tokens = re.finditer(r'"[^"]+"|\d+(?:\.\d+)?', src[head.end():end])
                values = [n for n in op.walk() if isinstance(n, (ast.NumberLiteral, ast.DfmPropertyLabel))]
                for value, match in zip(values, tokens, strict=True):
                    self.assertEqual((value.start_offset, value.end_offset),
                                     (head.end() + match.start(), head.end() + match.end()))
                    if match[0].startswith('"'):
                        self.assertTrue(isinstance(value, ast.DfmPropertyLabel) and value.name == match[0][1:-1])
                    else:
                        self.assertEqual(value.value, float(match[0]))
                self.check(f"LAYER {head[1]} 8\n" + src)
