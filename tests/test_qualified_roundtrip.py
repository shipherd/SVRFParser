"""Qualified layer operands must stay layer references after formatting."""

import os

from svrf_parser import ast
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class QualifiedRoundtripTests(CrossParserChecks):
    def test_literal_cell_list_fields_are_not_operands(self):
        src = 'LAYOUT CELL LIST Q::AND R::mixed'
        tree, _ = self.trees(src)
        self.assertEqual(SvrfPrinter().emit(tree), src)

    def test_infix_layer_components(self):
        cases = (
            'X = Q::"A B" AND R::"COPY"',
            'X = Q:"OR" XOR R:"B C"',
            'X = Q::"EDGE" AND R::"COPY"',
            'X = Q::"A B":M::"EDGE" NOT R:"D E"',
            r'X = Q::"a\" b" AND R::"c\\d"',
            'X = Q::U AND R::42',
        )
        for src in cases:
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                expr = tree.statements[0].expression
                self.assertIsInstance(expr, ast.BinaryOp)
                self.assertIsInstance(expr.left, ast.LayerRef)
                self.assertIsInstance(expr.right, ast.LayerRef)
                self.assertEqual(SvrfPrinter().emit(tree), src)
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(self.native(src, "--strict", "--format").decode().rstrip("\r\n"), src)
