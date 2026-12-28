"""MASK as a layer at the start of a formatted expression statement."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class MaskFormatEdges(CrossParserChecks):
    def test_print_then_operation(self):
        for measure in ("AREA", "PERIMETER", "EXTENT"):
            with self.subTest(measure=measure):
                src = (f"MASK = COPY 1\nDRC PRINT {measure} MASK AND MASK 2\n"
                       'MASK SVDB DIRECTORY "d" CCI')
                self.check(src)
                _, printed, op, command = self.trees(src)[0].statements
                layer, = printed.arguments
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertIsInstance(op, ast.BinaryOp)
                self.assertEqual((layer.name, op.op, op.left.name), ("MASK", "AND", "MASK"))
                self.assertEqual(command.keywords, ["MASK", "SVDB", "DIRECTORY"])

    def test_assignment_and_standalone_operation(self):
        src = "LAYER Mask 7\nOut = AND Mask 2\nOR Mask 3"
        self.check(src)
        _, assignment, op = self.trees(src)[0].statements
        self.assertEqual((assignment.expression.left.name, op.left.name), ("MASK", "MASK"))

    def test_rule_outputs(self):
        src = "LAYER MASK 7\nRC { (MASK)\nAND MASK 2\n(MASK) > 2 }"
        self.check(src)
        block = self.trees(src)[0].statements[-1]
        self.assertEqual([type(n) for n in block.body], [ast.LayerRef, ast.BinaryOp, ast.ConstrainedExpr])

    def test_nested_statements(self):
        for src in ("LAYER MASK 7\nDMACRO M { IF (1) { AND MASK 2 } ELSE { (MASK) } }",
                    "DFM SPEC SVRF S (MASK : B) [ B = COPY MASK\nAND MASK 2 ]"):
            with self.subTest(src=src):
                self.check(src)
                self.trees(src)
