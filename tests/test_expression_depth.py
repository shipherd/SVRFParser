"""Expression stack limits, token locations and recovery."""

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import NestingLimitError, ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


HEAD = "VARIABLE GainQ "


class ExpressionDepthTests(CrossParserChecks):
    def assert_limit(self, src, offset):
        line = src.count("\n", 0, offset) + 1
        col = offset - src.rfind("\n", 0, offset)
        for strict in (False, True):
            with self.subTest(strict=strict):
                with self.assertRaises(NestingLimitError) as caught:
                    parse(src, strict=strict)
                error = caught.exception
                self.assertEqual(error.code, "parser.nesting_limit")
                self.assertEqual((error.line, error.col, error.token.offset), (line, col, offset))
                result = validate_svrf(src, strict=strict)
                self.assertFalse(result.valid)
                diag, = result.diagnostics
                self.assertEqual((diag.message, diag.line, diag.col, diag.end_line, diag.end_col),
                                 ("Maximum nesting exceeded", line, col, line, col))
                self.check_diagnostics(src, [("parser.nesting_limit", "error", offset, offset)], strict)

    def test_group_depth_and_formatting(self):
        for depth in (200, 254):
            with self.subTest(depth=depth):
                expr = "(" * depth + "3" + ")" * depth
                src = HEAD + expr + "\n"
                tree, _ = self.trees(src)
                value, = tree.statements[0].values
                self.assertEqual((value.value, value.source_text), (3, expr))
                self.check(src)
                self.check(SvrfPrinter().emit(tree))

    def test_first_excessive_frame_is_fatal(self):
        # One statement and one root expression use two of the 256 frames.
        for depth in (255, 1200):
            with self.subTest(depth=depth):
                self.assert_limit(HEAD + "(" * depth + "3" + ")" * depth, 270)

    def test_mixed_frames_share_a_budget(self):
        before = HEAD + "ABS([1 + (" * 63 + "+("
        after = ")" + ")])" * 63
        src = before + "3" + after
        self.check(src)
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        self.assert_limit(before + "3 + 2" + after, len(before) + 4)

    def test_multiline_rhs_reports_the_operand(self):
        src = HEAD + "(" * 150 + "\r\n  " + "(" * 104 + "3 + 2" + ")" * 254
        self.assert_limit(src, src.index("2"))

    def test_nested_operator_and_call_boundaries(self):
        for opening, close in (("ABS(", ")"), ("[", "]"), ("+", ""), ("1 ? ", " : 0")):
            with self.subTest(opening=opening):
                self.check(HEAD + opening * 254 + "3" + close * 254)
                src = HEAD + opening * 255 + "3" + close * 255
                self.assert_limit(src, src.index("3"))

    def test_layer_prefix_and_optimized_boolean_chain(self):
        head = "LAYER A 1\nLAYER B 2\nX = "
        self.check(head + "COPY " * 254 + "A")
        self.assert_limit(head + "COPY " * 255 + "A", len(head) + 255 * len("COPY "))
        # The optimized Boolean path checks the chain before consuming its opener.
        self.check(head + "(A OR " * 254 + "B" + ")" * 254)
        self.assert_limit(head + "(A OR " * 255 + "B" + ")" * 255, len(head))

    def test_geometry_operands_share_the_expression_stack(self):
        head = "LAYER A 1\nLAYER B 2\nX = "
        for opening, close, count in (("SIZE ", " BY 1", 120),
                                      ("SIZE (", ") BY 1", 127),
                                      ("A SIZE BY 1 INSIDE OF (", ")", 127),
                                      ("OR (", ") B", 127),
                                      ("ORNET A (", ")", 127)):
            with self.subTest(opening=opening):
                groups = 254 - count * (1 + opening.count("("))
                before = head + opening * count + "(" * groups
                after = ")" * groups + close * count
                self.check(before + "B" + after)
                self.assert_limit(before + "(B)" + after, len(before) + 1)

    def test_direct_size_chain_validates_all_the_way_to_the_input(self):
        before = "LAYER A 1\nX = " + "SIZE " * 254
        after = " BY 1" * 254
        src = before + "A" + after
        tree, _ = self.trees(src)
        layer = tree.statements[-1].expression
        for _ in range(254):
            self.assertEqual(layer.op, "SIZE")
            layer, = layer.operands
        self.assertEqual(layer.name, "A")
        self.check(src)
        self.assert_limit(before + "SIZE A BY 1" + after, len(before) + len("SIZE "))
        # The innermost operand is still inside the assignment's cycle check.
        self.check(before + "X" + after, "semantic.assignment.cycle", "X")

    def test_size_distance_grouping(self):
        for src in ("X = SIZE (SIZE A BY 1) BY 2", "X = SIZE (SIZE A BY 1) BY 2 OVERUNDER",
                    "X = SIZE (SIZE A BY 1 OVERUNDER) BY 2"):
            with self.subTest(src=src):
                self.trees(src)

    def test_operation_values_retain_order_and_roles(self):
        src = "X = SIZE (ORNET LeftQ RightQ) BY OuterQ INSIDE OF ExtraQ STEP StepQ"
        layer = "semantic.reference.undefined"
        scalar = "semantic.reference.scalar_undefined"
        fields = (("LeftQ", layer), ("RightQ", layer), ("OuterQ", scalar),
                  ("ExtraQ", layer), ("StepQ", scalar))
        self.check_diagnostics(src, [(code, "error", src.index(name), src.index(name) + len(name))
                                     for name, code in fields], ordered=True)

    def test_conditional_field_probe_cannot_discard_a_depth_error(self):
        head = ("LAYER M 1\nLAYER N 2\nOUT = DFM DV M < .125"
                " DVPARAMS N low -.25 high 1.25 sync > .5\n#IFDEF F\nMAXIMUM ")
        self.check(head + "(" * 253 + "3" + ")" * 253 + "\n#ENDIF")
        self.assert_limit(head + "(" * 254 + "3" + ")" * 254 + "\n#ENDIF", len(head) + 254)

    def test_postfix_size_lookahead_cannot_retry_a_depth_error(self):
        # The probe starts inside the right operand of OR, one frame deeper
        # than a retry after the OR has been reduced.
        head = "LAYER A 1\nLAYER B 2\nX = A OR B\nSIZE BY "
        self.check(head + "(" * 252 + "3" + ")" * 252)
        self.assert_limit(head + "(" * 253 + "3" + ")" * 253, len(head) + 253)

    def test_syntax_recovery_restores_the_full_budget(self):
        src = (HEAD + "(" * 200 + "3 + " + ")" * 200 + "\n"
               "VARIABLE NextQ " + "(" * 254 + "4" + ")" * 254)
        with self.assertRaises(ParseError) as caught:
            parse(src, strict=True)
        self.assertNotIsInstance(caught.exception, NestingLimitError)
        tree, warnings = parse_with_diagnostics(src)
        warning, = warnings
        self.assertEqual((warning.code, warning.start_offset), ("parser.parse_error", src.index(")")))
        err, following = tree.statements
        self.assertIsInstance(err, ast.ErrorNode)
        self.assertEqual(following.values[0].value, 4)
