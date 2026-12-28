"""Numeric-looking layer names and neighboring numeric tokens."""

from svrf_parser import Lexer, parse
from svrf_parser.exceptions import SVRFError
from svrf_parser.tokens import TokenType as T
from tests.parser_checks import CrossParserChecks


class NumericNameEdgeTests(CrossParserChecks):
    def test_layer_names_and_reference_spans(self):
        for prefix, part in (("Q:", "1.2A"), ("Q::", "1E23A"), ("", "1..2A"),
                             ("", "12.34_5"), ("", "1.2e23x"), ("", "1E2A")):
            name = prefix + part
            with self.subTest(name=name):
                src = f"  LAYER {name} 7\r\nZ = COPY {name}"
                tree, _ = self.trees(src)
                layer, assignment = tree.statements
                self.assertEqual((layer.name, layer.numbers), (name.upper(), [7]))
                ref = assignment.expression.operand
                self.assertEqual((ref.name, ref.source_text), (name.upper(), name))
                self.assertEqual((ref.start_offset, ref.end_offset), (src.rindex(name), len(src)))
                token = Lexer(src).tokens()[-2]
                self.assertEqual((token.type, token.raw, token.line, token.col),
                                 (T.IDENT, part, 2, 10 + len(prefix)))
                self.assertEqual((token.offset, token.end_offset), (src.rindex(part), len(src)))

    def test_numbers_and_arithmetic(self):
        expr = "1e-3+2.E+2*.25-3.^2"
        tokens = Lexer(expr).tokens()[:-1]
        self.assertEqual([t.raw for t in tokens], ["1e-3", "+", "2.E+2", "*", ".25", "-", "3.", "^", "2"])
        self.assertEqual([t.value for t in tokens if t.type == T.NUMBER], [.001, 200, .25, 3, 2])
        self.assertEqual([(t.offset, t.end_offset) for t in tokens],
                         [(0, 4), (4, 5), (5, 10), (10, 11), (11, 14), (14, 15), (15, 17), (17, 18), (18, 19)])

    def test_voltage_label_and_interval(self):
        label = "LUP.3:0.4V__1.35V"
        tree, _ = self.trees(label + " { AREA Q:1>=1e-3<2E+1 }")
        rule, = tree.statements
        self.assertEqual(rule.name, label)
        op, = rule.body
        self.assertEqual(op.operands[0].name, "Q:1")
        self.assertEqual([(c.op, c.value.value) for c in op.constraints], [(">=", .001), ("<", 20)])

    def test_malformed_scalars(self):
        for raw in ("1..2", "1.2.3", "1e+", "1.2E", "1e-23X", "1.2A", "1E23A"):
            with self.subTest(raw=raw), self.assertRaises(SVRFError):
                parse("LAYOUT PROPERTY TEXT " + raw, strict=True)
        self.check("LAYOUT PROPERTY TEXT 6.4um", "validation.parse_error", "4um")
