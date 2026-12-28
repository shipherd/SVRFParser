import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


OP = "DFM STRIPE"


class StripeTests(CrossParserChecks):
    def test_wrapped_fields_spans_and_format(self):
        sep = "\r\n // wrapped\r\n "
        body = sep.join(("dfm", "sTrIpE", "Mask", "0.75", "2", "vErtical",
                         "distribute", "1", "ignore_resolution"))
        tree, _ = self.trees("Out = " + body + "\nNext = Mask")
        out, following = tree.statements
        op = out.expression
        self.assertEqual((op.op, op.source_text, op.constraints, following.name), (OP, body, [], "NEXT"))
        layer, width, separation = op.operands
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, width.value, separation.value), ("MASK", 0.75, 2))
        self.assertEqual([x.source_text for x in op.operands], ["Mask", "0.75", "2"])
        axis, mode, ignore = op.modifiers
        self.assertTrue(all(isinstance(x, ast.GeometryOption) for x in op.modifiers))
        self.assertEqual([x.kind for x in op.modifiers], ["VERTICAL", "DISTRIBUTE", "IGNORE_RESOLUTION"])
        self.assertEqual([x.source_text for x in op.modifiers],
                         ["vErtical", "distribute" + sep + "1", "ignore_resolution"])
        value, = mode.arguments
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual((axis.arguments, value.value, value.source_text, ignore.arguments), ([], 1, "1", []))
        self.assertEqual(SvrfPrinter().emit(tree).splitlines()[0],
                         "OUT = DFM STRIPE MASK 0.75 2 VERTICAL DISTRIBUTE 1 IGNORE_RESOLUTION")

    def test_distribution_modes_and_scalar_expressions(self):
        for mode in range(7):
            with self.subTest(mode=mode):
                self.check(f"LAYER Wire 4\nBands = DFM STRIPE Wire 2 3 HORIZONTAL DISTRIBUTE {mode}")
        src = ("LAYER Wire 4\nVARIABLE W 2\nVARIABLE Gap 3\nVARIABLE Mode 1\n"
               "Bands = DFM STRIPE Wire (W + 1) Gap / 2 HORIZONTAL DISTRIBUTE (Mode + 1)")
        self.check(src)
        tree, _ = self.trees(src)
        op = tree.statements[-1].expression
        _, width, separation = op.operands
        mode, = op.modifiers[1].arguments
        self.assertEqual([(x.op, x.source_text) for x in (width, separation, mode)],
                         [("+", "(W + 1)"), ("/", "Gap / 2"), ("+", "(Mode + 1)")])

    def test_inputs_and_boundaries(self):
        tree, _ = self.trees('Out = DFM STRIPE "Track" 1 2 VERTICAL IGNORE_RESOLUTION\n'
                             'DISTRIBUTE = DFM STRIPE VERTICAL::Line $W Params::Gap HORIZONTAL\n'
                             'IGNORE_RESOLUTION { COPY Out }')
        first, second, rule = tree.statements
        self.assertIsInstance(first.expression.operands[0], ast.StringLiteral)
        self.assertEqual([x.kind for x in first.expression.modifiers], ["VERTICAL", "IGNORE_RESOLUTION"])
        self.assertEqual((second.name, rule.name), ("DISTRIBUTE", "IGNORE_RESOLUTION"))
        self.assertEqual([x.source_text for x in second.expression.operands], ["VERTICAL::Line", "$W", "Params::Gap"])
        self.assertEqual([x.kind for x in second.expression.modifiers], ["HORIZONTAL"])
        body = "DFM STRIPE (Wire OR Track) 1 2\nVERTICAL"
        tree, _ = self.trees("Out = " + body + " OR Base")
        union = tree.statements[0].expression
        self.assertEqual((union.op, union.left.source_text, union.left.operands[0].op), ("OR", body, "OR"))
        for lhs in ("DISTRIBUTE", "HORIZONTAL", "IGNORE_RESOLUTION", "VERTICAL::Named"):
            tree, _ = self.trees("R { " + body + "\n" + lhs + " OR Base }")
            stripe, union = tree.statements[0].body
            self.assertEqual((stripe.source_text, union.left.name), (body, lhs.upper()))

    def test_invalid_fields_preserve_following_definition(self):
        complete = "Wire 1 2 HORIZONTAL"
        tails = ["", "Wire", "Wire 1", "Wire 1 2", "Wire 1 2 H", "Wire 1 2 3 VERTICAL",
                 'Wire "1" 2 VERTICAL', 'Wire 1 "2" VERTICAL', "Wire 1\nVERTICAL",
                 "Wire 1 2\nDISTRIBUTE 2", "Wire 1 2 IGNORE_RESOLUTION VERTICAL",
                 "(Wire 1 2 VERTICAL", "Wire (1 2 VERTICAL"]
        tails.extend(complete + suffix for suffix in (
            " HORIZONTAL", "\nVERTICAL", " DISTRIBUTE", " DISTRIBUTE\nIGNORE_RESOLUTION",
            ' DISTRIBUTE "1"', " DISTRIBUTE (2", " DISTRIBUTE 1\nDISTRIBUTE 2",
            " IGNORE_RESOLUTION\nIGNORE_RESOLUTION", " IGNORE_RESOLUTION DISTRIBUTE 1",
            " 2", " extra", " > 2", " [val = 1]"))
        for tail in tails:
            with self.subTest(tail=tail):
                src = "Broken = DFM STRIPE " + tail + "\nKeep = Wire"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)

    def test_missing_field_preserves_next_infix(self):
        for tail in ("", "Wire", "Wire 1", "Wire 1 2", "Wire 1 2 VERTICAL DISTRIBUTE"):
            with self.subTest(tail=tail):
                tree, errors = parse_with_diagnostics("R { DFM STRIPE " + tail + "\nWire OR Track }")
                self.assertEqual(len(errors), 1)
                broken, union = tree.statements[0].body
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual((union.op, union.left.name), ("OR", "WIRE"))
