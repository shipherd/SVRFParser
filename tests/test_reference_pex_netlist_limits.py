"""Whole external netlist settings, indexed without embedding the listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_netlist_limits
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_UNIT = "PEX NETLIST CAPACITANCE UNIT"
_WRAP = "PEX NETLIST LINEWRAP"
_PREFIX = "PEX NETLIST NODE PREFIX"
_CASES = {
    _UNIT: {1: ast.GeometryOption, 2: ast.NumberLiteral, 3: ast.GeometryOption, 4: ast.NumberLiteral},
    _WRAP: {1: ast.NumberLiteral, 3: ast.GeometryOption},
    _PREFIX: {2: ast.TraceName},
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexNetlistLimitsTests(CrossParserChecks):
    def site(self, node, kind, src, start, end):
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for offset, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1 + src.count("\n", 0, offset), offset - src.rfind("\n", 0, offset)))

    def test_complete_settings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_CASES))
        self.assertEqual(set(pages), set(_CASES))
        for title, cases in _CASES.items():
            for index, kind in cases.items():
                with self.subTest(title=title, block=index):
                    src = pages[title][index - 1]
                    *words, field = re.finditer(r"\S+", src)
                    self.assertEqual([word[0].upper() for word in words], title.split())
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.site(node, ast.Directive, src, words[0].start(), field.end())
                    self.assertEqual(node.keywords, title.split())
                    self.assertIsNone(node.property_block)
                    arg, = node.arguments
                    self.site(arg, kind, src, *field.span())
                    role = "scalar" if kind is ast.NumberLiteral else "literal"
                    self.assertEqual(list(pex_netlist_limits.fields(node)), [(role, arg)])
                    if kind is ast.NumberLiteral:
                        self.assertEqual(arg.value, float(field[0]))
                    elif kind is ast.GeometryOption:
                        self.assertEqual((arg.kind, arg.arguments), (field[0].upper(), []))
                    else:
                        self.assertTrue(arg.name == field[0])
                    self.check(src)
                    self.check(src, strict=False)
