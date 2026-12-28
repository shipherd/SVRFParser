"""Check PEX unused-device filter operands against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexFilterUnused(CrossParserChecks):
    def test_filter_listing(self):
        title = "PEX NETLIST FILTER UNUSED OPTION"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 4)
        # Only the third listing is SVRF; the others are netlists.
        src = blocks[2]
        tree, _ = self.trees(src)
        self.check(src)
        rows = list(re.finditer(r"(?m)^\s*(PEX[^\r\n]*)", src, re.I))
        self.assertEqual(len(rows), 2)
        word = re.compile(r"\S+")
        device = re.compile(r"(\w+)\((\w+)\)")
        for node, row, count in zip(tree.statements, rows, (4, 5), strict=True):
            tokens = list(word.finditer(src, *row.span(1)))
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, (title + "S").split())
            self.assertEqual(node.keywords, [token[0].upper() for token in tokens[:5]])
            self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
            self.assertEqual(len(node.arguments), count)
            fields = tokens[5:5+count]
            for opt, token in zip(node.arguments, fields, strict=True):
                self.assertIsInstance(opt, ast.GeometryOption)
                self.assertEqual(opt.kind, token[0].upper())
                if opt.kind == "DEVICES":
                    self.assertEqual((opt.start_offset, opt.end_offset), (token.start(), tokens[-1].end()))
                    selector, = opt.arguments
                    self.assertIsInstance(selector, ast.DeviceSelector)
                    match = device.fullmatch(src, *tokens[-1].span())
                    self.assertIsNotNone(match)
                    self.assertEqual((selector.start_offset, selector.end_offset), match.span())
                    for group, value in enumerate((selector.component_type, selector.component_subtype), 1):
                        self.assertIsInstance(value, ast.TraceName)
                        self.assertTrue(value.name == match[group])
                        self.assertEqual((value.start_offset, value.end_offset), match.span(group))
                else:
                    self.assertEqual(opt.arguments, [])
                    self.assertEqual((opt.start_offset, opt.end_offset), token.span())
            self.assertEqual(node.arguments[-1].end_offset, node.end_offset)
