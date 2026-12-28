import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmSegmentTests(CrossParserChecks):
    def operation(self, text):
        tree, _ = self.trees("Result = " + text + "\nKeep = Rims")
        result, following = tree.statements
        op = result.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.op, op.source_text, op.constraints, following.name),
                         ("DFM SEGMENT", text, [], "KEEP"))
        return op

    def test_count_preserves_alternate_output(self):
        direct = self.operation("dfm segment Rims 3.5")
        alternate = self.operation("dfm segment (\nRims\n) 3.5")
        self.assertFalse(direct.structurally_equal(alternate))
        self.assertIsInstance(direct.operands[0], ast.LayerRef)
        group, count = alternate.operands
        self.assertIsInstance(group, ast.ConstrainedExpr)
        self.assertEqual((group.source_text, group.expr.source_text), ("(\nRims\n)", "Rims"))
        self.assertEqual((group.expr.name, count.value, alternate.modifiers), ("RIMS", 3.5, []))
        self.assertEqual(SvrfPrinter().emit(alternate), "DFM SEGMENT (RIMS) 3.5")
        self.assertEqual(self.operation("DFM SEGMENT Rims 0").operands[1].value, 0)

    def test_length_pair_and_modes(self):
        plain = self.operation("DFM SEGMENT (Rims OR Ribs) 2 0")
        self.assertEqual((len(plain.operands), plain.modifiers), (3, []))
        self.assertEqual(SvrfPrinter().emit(plain), "DFM SEGMENT (RIMS OR RIBS) 2 0")
        for mode in (0, 2, 3, 4, 5, 6):
            with self.subTest(mode=mode):
                op = self.operation(f'DFM SEGMENT ("rimName") .75 .25 distribute {mode}')
                layer, primary, gap = op.operands
                self.assertIsInstance(layer.expr, ast.StringLiteral)
                self.assertEqual((layer.expr.value, primary.value, gap.value), ("rimName", .75, .25))
                option, = op.modifiers
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), ("DISTRIBUTE", f"distribute {mode}"))
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.value, value.source_text), (mode, str(mode)))

    def test_wrapped_scalar_expressions(self):
        text = ("dfm\nsegment\n(\r\nRims\r\n)\n(unitSize * 2)\n// gap\nslotSize\n"
                "distribute\r\nplaceMode")
        op = self.operation(text)
        layer, first, second = op.operands
        self.assertEqual((layer.expr.source_text, first.source_text, second.name),
                         ("Rims", "(unitSize * 2)", "SLOTSIZE"))
        self.assertEqual(op.modifiers[0].source_text, "distribute\r\nplaceMode")
        self.assertEqual(SvrfPrinter().emit(op), "DFM SEGMENT (RIMS) (UNITSIZE * 2) SLOTSIZE DISTRIBUTE PLACEMODE")
        self.check("LAYER Sheet 7\nRims = LENGTH Sheet > 1\nVARIABLE unitSize 3\n"
                   "VARIABLE slotSize 2\nVARIABLE placeMode 4\nResult = " + text)

    def test_boundaries(self):
        wrapped = self.operation("DFM SEGMENT\nMask 2")
        self.assertEqual(wrapped.operands[0].name, "MASK")
        for tail in ("3", "3 2", "3 2 DISTRIBUTE 4"):
            with self.subTest(tail=tail):
                op = "DFM SEGMENT Rims " + tail
                tree, _ = self.trees(f"R {{ {op}\nDISTRIBUTE = Rims\n{op}\nDISTRIBUTE OR Ribs\n{op} OR Ribs }}")
                first, definition, second, separate, joined = tree.statements[0].body
                self.assertEqual((first.source_text, definition.name, second.source_text), (op, "DISTRIBUTE", op))
                self.assertEqual((separate.left.name, joined.left.source_text), ("DISTRIBUTE", op))

    def test_missing_operand_does_not_claim_following_statement(self):
        for prefix, following, kind in (("", "LAYER Rims 7", ast.LayerDef),
                                        ("Rims 2 3 DISTRIBUTE", "Rims OR Ribs", ast.BinaryOp)):
            with self.subTest(prefix=prefix):
                tree, errors = parse_with_diagnostics(f"Broken = DFM SEGMENT {prefix}\n{following}")
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, kept = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertIsInstance(kept, kind)
                self.assertEqual(kept.source_text, following)

    def test_invalid_fields_preserve_next_definition(self):
        for tail in ("", "Rims", "DISTRIBUTE 2", "Rims\nDISTRIBUTE 2", "Rims 4\nDISTRIBUTE 2",
                     "Rims 4 DISTRIBUTE\n2", "Rims 3 4 DISTRIBUTE 0 DISTRIBUTE\n4",
                     "Rims 3 4 DISTRIBUTE", "Rims 3 4 DISTRIBUTE\nDISTRIBUTE 4",
                     "Rims 3 4 DISTRIBUTE 0\nDISTRIBUTE 3", 'Rims "x"', 'Rims 3 "x"',
                     'Rims 3 4 DISTRIBUTE "x"', "Rims 2 3 4", "Rims 2 3 Extra", "Rims 2 3 < 1",
                     "Rims 2 3 DISTRIBUTE 3 4", "Rims 2 3 [stray = 2]", "Rims 2 3 DISTRIBUTE [bad = 4]",
                     "Rims (2 OR Ribs)", "Rims 2 3 DISTRIBUTE OR Ribs", "Rims 3 (4", "Rims (3",
                     "Rims 1 2 DISTRIBUTE (0", "() 3", "(Rims 3"):
            with self.subTest(tail=tail):
                src = "Broken = DFM SEGMENT " + tail + "\nKeep = Rims"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
