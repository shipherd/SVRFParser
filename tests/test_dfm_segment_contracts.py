from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class DfmSegmentContracts(CrossParserChecks):
    def test_wrapped_arithmetic_and_following_operations(self):
        src = ("R { DFM SEGMENT (A) 2 +\n3\n(4 * 2)\nDISTRIBUTE 6\n- 2\n"
               "A OR B\nDFM SEGMENT B 1 +\nMAX(2, 3)\nCOPY A }")
        tree, _ = self.trees(src)
        pair, infix, count, prefix = tree.statements[0].body
        self.assertEqual([x.source_text for x in pair.operands], ["(A)", "2 +\n3", "(4 * 2)"])
        self.assertEqual(pair.modifiers[0].arguments[0].source_text, "6\n- 2")
        self.assertEqual(count.operands[1].source_text, "1 +\nMAX(2, 3)")
        self.assertEqual((infix.source_text, prefix.source_text), ("A OR B", "COPY A"))

    def test_incomplete_arithmetic_keeps_following_operation(self):
        for args, site, following in (("4 +", "4", "A OR B"),
                                      ("2 3 *", "3", "COPY A"),
                                      ("2 3 DISTRIBUTE 6\n-", "6", "A AND B")):
            with self.subTest(args=args):
                src = f"R {{ DFM SEGMENT A {args}\n{following} }}"
                self.check(src, "validation.parse_error", site)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual(len(errors), 1)
                broken, kept = tree.statements[0].body
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(kept.source_text, following)

    def test_numeric_fields_reject_hidden_non_numeric_operands(self):
        for args, site in (("2 + DISTRIBUTE 4", "2"),
                           ("(A OR B) * 2", "("),
                           ('2 (3 + "x")', "("),
                           ("2 3 DISTRIBUTE -(A OR B)", "-")):
            with self.subTest(args=args):
                self.check(f"X = DFM SEGMENT A {args}\nLAYER Z 1", "validation.parse_error", site)
