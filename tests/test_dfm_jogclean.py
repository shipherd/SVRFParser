import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmJogcleanTests(CrossParserChecks):
    def test_fields_spans_and_format(self):
        for sep in (" ", "\r\n // wrapped\r\n "):
            with self.subTest(separator=sep):
                body = sep.join(("dfm", "JogClean", "Mask", "jOgX", "0", "jogy", "9.25", "Adjacent"))
                tree, _ = self.trees("Clip = " + body)
                op = tree.statements[0].expression
                self.assertIsInstance(op, ast.DRCOp)
                self.assertEqual((op.op, op.source_text, op.constraints), ("DFM JOGCLEAN", body, []))
                layer, = op.operands
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((layer.name, layer.source_text), ("MASK", "Mask"))
                x, y, flag = op.modifiers
                for option, key, literal in ((x, "jOgX", "0"), (y, "jogy", "9.25")):
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), (key.upper(), key + sep + literal))
                    number, = option.arguments
                    self.assertIsInstance(number, ast.NumberLiteral)
                    self.assertEqual((number.value, number.source_text), (float(literal), literal))
                self.assertIsInstance(flag, ast.GeometryOption)
                self.assertEqual((flag.kind, flag.arguments, flag.source_text), ("ADJACENT", [], "Adjacent"))
                self.assertEqual(SvrfPrinter().emit(tree).strip(), "CLIP = DFM JOGCLEAN MASK JOGX 0 JOGY 9.25 ADJACENT")

    def test_derived_layer_and_scalar_expressions(self):
        src = ("LAYER Wire 2\nLAYER Via 5\nVARIABLE StepX 7\nVARIABLE StepY 9\n"
               "Clip = DFM JOGCLEAN (Wire OR Via) JOGX StepX * 2 JOGY (StepY + 1)")
        tree, _ = self.trees(src)
        op = tree.statements[-1].expression
        layer, = op.operands
        x, y = op.modifiers
        self.assertEqual((layer.op, layer.source_text), ("OR", "(Wire OR Via)"))
        for option, operator, name, text in ((x, "*", "STEPX", "StepX * 2"), (y, "+", "STEPY", "(StepY + 1)")):
            value, = option.arguments
            self.assertIsInstance(value, ast.BinaryOp)
            self.assertEqual((value.op, value.left.name, value.source_text), (operator, name, text))
        self.check(src)

    def test_keyword_boundaries(self):
        body = "DFM JOGCLEAN Wire JOGX 7 JOGY 0"
        tree, _ = self.trees("Clip = " + body + "\nADJACENT = Wire\nJOGY { COPY Wire }")
        clip, assignment, rule = tree.statements
        self.assertEqual((clip.expression.source_text, assignment.name, rule.name), (body, "ADJACENT", "JOGY"))
        tree, _ = self.trees("R { " + body + "\nADJACENT OR Pad\n" + body + " ADJACENT OR Pad\nJOGX::Clip OR Pad }")
        first, following, union, qualified = tree.statements[0].body
        self.assertEqual((first.source_text, following.left.name), (body, "ADJACENT"))
        self.assertEqual((union.op, union.left.source_text, qualified.left.name), ("OR", body + " ADJACENT", "JOGX::CLIP"))

    def test_malformed_fields_recover_at_next_definition(self):
        for tail in (
            "", "JOGX 7 JOGY 8", "Wire", "Wire Pad JOGX 7 JOGY 8", "Wire JOGY 8 JOGX 7",
            "Wire JOGX", "Wire JOGX\nJOGY 8", "Wire JOGX 7", "Wire JOGX 7 JOGY",
            "Wire JOGX 7 JOGY\nADJACENT", 'Wire JOGX "x" JOGY 8', 'Wire JOGX 7 JOGY\n"8"',
            "Wire JOGX > 7 JOGY 8", "Wire JOGX 7 ADJACENT JOGY 8", "Wire JOGX 7\nJOGX 6 JOGY 8",
            "(Wire JOGX 7 JOGY 8", "Wire JOGX 7 JOGY (Dy + 1",
            *("Wire JOGX 7 JOGY 8 " + extra for extra in (
                "JOGY 6", "ADJACENT\nADJACENT", "ADJACENT 3", "ADJACENT + 3", "EXTRA", "4", "> 1", "[bad = 4]")),
        ):
            with self.subTest(tail=tail):
                src = "Broken = DFM JOGCLEAN " + tail + "\nADJACENT = COPY Wire"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "ADJACENT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    bad, keep = json.loads(self.native(src, "--ast"))["statements"]
                    self.assertEqual((bad["type"], keep["name"]), ("ErrorNode", "ADJACENT"))

    def test_incomplete_field_does_not_take_following_infix(self):
        src = "R { DFM JOGCLEAN Wire JOGX 7 JOGY\nADJACENT OR Pad }"
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, following = tree.statements[0].body
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual((following.op, following.left.name), ("OR", "ADJACENT"))
        if os.getenv("SVRF_NATIVE_EXE"):
            bad, keep = json.loads(self.native(src, "--ast"))["statements"][0]["body"]
            self.assertEqual((bad["type"], keep["op"], keep["left"]["name"]), ("ErrorNode", "OR", "ADJACENT"))
