import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import LAYER_EXPRESSION, SCALAR_EXPRESSION, LITERAL_STRING, annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter

PRE = "LAYER A 1\nLAYER B 2\nLAYER Zone 3\nVARIABLE K 2\nCONNECT A B\n"


class NetRatioTests(unittest.TestCase):
    def read(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_formula_and_constraint_are_separate_in_either_order(self):
        formula = "[ MAX(AREA(A), K) / COUNT(B) ]"
        for parts in ((formula, "> 3"), ("> 3", formula)):
            src = PRE+"Out = NET AREA RATIO A B "+" ".join(parts)+"\nNext { COPY A }"
            t = self.read(src)
            op = t.statements[-2].expression
            self.assertEqual([v.name for v in op.operands], ["A", "B"])
            bound, = op.constraints
            bracket, = op.modifiers
            self.assertEqual((bound.source_text, bracket.source_text), ("> 3", formula))
            value, = bracket.items
            self.assertEqual((value.op, value.left.name, value.left.args[0].name, value.right.name),
                             ("/", "MAX", "AREA", "COUNT"))
            tags = annotate_expression_contexts(t)
            self.assertIn(LAYER_EXPRESSION, tags.get(value.right.args[0]))
            self.assertIn(SCALAR_EXPRESSION, tags.get(value.left.args[1]))
            value.left.args[1].name = "REPLACEMENT"
            bound.value.value = 17
            printed = SvrfPrinter().emit(t)
            self.assertTrue(t.structurally_equal(parse(printed, strict=True)))
            self.assertEqual(t.statements[-1].name, "NEXT")

    def test_ratio_math_precedence(self):
        s = "Out = NET AREA RATIO A [2 ^ 3 * 4 / 5 + !!K && ~1] > 0"
        v = self.read(s).statements[0].expression.modifiers[0].items[0]
        self.assertEqual((v.op, v.left.op, v.left.left.op, v.left.left.left.op, v.left.left.left.left.op),
                         ("&&", "+", "/", "*", "^"))
        self.assertEqual((v.left.right.op, v.left.right.operand.op, v.right.op), ("!", "!", "~"))

    def test_legacy_inputs_and_typed_report(self):
        src = PRE+'Out = NET AREA RATIO A SCALE BY K COUNT ONLY OVER B PERIMETER ONLY > 2 ACCUMULATE A B\n'
        src += 'RDB ONLY MiXeD.rdb MAG 2 BY LAYER DETAILED B MAXIMUM 7 A\nNext { COPY A }'
        t = self.read(src)
        op = t.statements[-2].expression
        a, b = op.operands
        self.assertEqual((a.layer.name, a.scale.name, a.over, a.mode), ("A", "K", False, "COUNT ONLY"))
        self.assertEqual((b.layer.name, b.scale, b.over, b.mode), ("B", None, True, "PERIMETER ONLY"))
        acc, report = op.modifiers
        mag, by, first, second = report.fields
        self.assertEqual((report.only, report.destination.value, report.destination.source_text),
                         (True, "MiXeD.rdb", "MiXeD.rdb"))
        self.assertEqual((mag.kind, by.kind, first.layer.name, first.maximum.value, second.layer.name),
                         ("MAG", "BY LAYER DETAILED", "B", 7, "A"))
        self.assertEqual([n.name for n in acc.arguments], ["A", "B"])
        self.assertIn(LITERAL_STRING, annotate_expression_contexts(t).get(report.destination))
        self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)

    def test_report_continuation_does_not_swallow_infix_result(self):
        for field in ('RDB "Output"\n B MAXIMUM 4', "ACCUMULATE B"):
            s = "Rule {\n T = NET AREA RATIO A B > 1 "+field+"\n T NOT INSIDE B\n}"
            assignment, result = self.read(s).statements[0].body
            self.assertEqual((assignment.name, result.op), ("T", "NOT INSIDE"))
            self.assertNotIn("NOT INSIDE", assignment.expression.source_text)

    def test_variant_functions_and_output_constraints(self):
        cases = [
            ('A [COUNT(A)] > 1 INSIDE OF LAYER Zone BY NET', None),
            ('ACCUMULATE A B > 0 [VALUE(A) + VALUE(B)]', None),
            ('COUPLED A B > 0 [MIN(K, AREA())] UNIQUE', None),
            ('A B > 0 [AREA(Zone)]', "input"), ('A > 1', "formula"),
            ('COUPLED A B > 0 [AREA(A)]', "arity"), ('ACCUMULATE A B > 0 [AREA(A)]', "function"),
            ('A B > 0 [MAX(K)]', "arity"), ('A B > 0 [COUNT(A+B)]', "input"),
            ('A B > 1 [AREA(A)] [AREA(B)]', "duplicate"), ('A B > 0 RDB o BY LAYER', "by_layer"),
            ('A B > 0 RDB o MAG 0', "mag"), ('A B > 0 RDB o A MAXIMUM 2.5', "maximum"),
            ('A B == 0 RDB o', "zero_report"), ('A B > 0 RDB o Zone', "input"),
            ('A B > 0 ACCUMULATE A B', "accumulate"),
            ('A B > 0 INSIDE OF LAYER Zone RDB o', "inside"),
            ('A B > 0 ACCUMULATE A INSIDE OF LAYER Zone', "inside"),
            ('OVER A B > 0', "over"), ('A OVER B OVER A > 0', "over"),
        ]
        for row, code in cases:
            with self.subTest(row=row):
                s = PRE+"Out = NET AREA RATIO "+row
                self.read(s)
                ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                self.assertEqual([d.code for d in ds], ["semantic.ratio."+code] if code else [])

    def test_invalid_field_does_not_consume_following_definition(self):
        for suffix in ("[AREA(A) + ]", "[AREA(A)", "[]", "RDB", "RDB out.rdb MAG", "OVER"):
            s = "Broken = NET AREA RATIO A B > 1 "+suffix+"\nNext { COPY B }"
            if suffix == "OVER":
                s = "Broken = NET AREA RATIO A OVER\nNext { COPY B }"
            with self.subTest(suffix=suffix):
                with self.assertRaises(ParseError):
                    parse(s, strict=True)
                self.assertEqual(parse(s).statements[-1].name, "NEXT")
