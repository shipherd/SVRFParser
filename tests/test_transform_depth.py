"""SHIFT and PUSH operands share the Pratt expression budget."""

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import NestingLimitError, ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "LAYER A 1\nX = "


class TransformDepthTests(CrossParserChecks):
    def assert_boundary(self, before, after):
        source = before + "A" + after
        excessive = before + "(A)" + after
        offset = len(before) + 1
        for strict in (False, True):
            with self.subTest(strict=strict):
                self.check(source, strict=strict)
                with self.assertRaises(NestingLimitError) as caught:
                    parse(excessive, strict=strict)
                self.assertEqual(caught.exception.token.offset, offset)
                self.check_diagnostics(excessive, [("parser.nesting_limit", "error", offset, offset)], strict)

    def test_direct_and_grouped_operands(self):
        for opening, closing, count in (("SHIFT ", " BY 1 2", 254),
                                        ("PUSH ", "", 254),
                                        ("SHIFT (", ") BY 1 2", 127),
                                        ("PUSH (", ") LIGHT", 127)):
            with self.subTest(opening=opening):
                self.assert_boundary(HEAD + opening * count, closing * count)

    def test_mixed_operands_and_axis_ownership(self):
        before = HEAD + "SHIFT PUSH " * 127
        after = " BY 1 2" * 127
        self.assert_boundary(before, after)
        layer = parse(before + "A" + after, strict=True).statements[-1].expression
        for _ in range(127):
            self.assertEqual(layer.op, "SHIFT")
            axes, = layer.modifiers
            self.assertEqual(axes.source_text, "BY 1 2")
            push, = layer.operands
            self.assertEqual(push.op, "PUSH")
            layer = push.operand
        self.assertEqual((layer.name, layer.start_offset), ("A", len(before)))

    def test_push_fields_keep_their_own_sites(self):
        opening = "PUSH LIGHT "
        before = HEAD + opening * 254
        self.assert_boundary(before, " LOCATE A")
        layer = parse(before + "A LOCATE A", strict=True).statements[-1].expression
        for index in range(254):
            self.assertEqual(layer.modifier_site(0).start_offset, len(HEAD) + len(opening) * index + len("PUSH "))
            self.assertEqual(len(layer.modifiers), 2 if index == 253 else 1)
            layer, = layer.operands
        self.assertEqual(layer.name, "A")

    def test_wrapped_and_mixed_push_fields(self):
        self.assert_boundary(HEAD + "PUSH LIGHT\n" * 254, "")
        self.assert_boundary(HEAD + "PUSH LIGHT SHIFT " * 127, " BY 1 2 NOHCELLS" * 127)

    def test_mixed_size_copy_and_cycle(self):
        before = HEAD + "PUSH SHIFT SIZE COPY " * 63 + "PUSH SHIFT "
        after = " BY 1 2" + " BY 3 BY 1 2" * 63
        self.assert_boundary(before, after)
        self.check(before + "X" + after, "semantic.assignment.cycle", "X")

    def test_missing_axis_restores_the_full_budget(self):
        broken = HEAD + "PUSH " * 220 + "SHIFT A BY 1"
        following = "Y = " + "SHIFT PUSH " * 127 + "A" + " BY 1 2" * 127
        source = broken + "\n" + following
        with self.assertRaises(ParseError) as caught:
            parse(source, strict=True)
        self.assertNotIsInstance(caught.exception, NestingLimitError)
        self.assertEqual(caught.exception.token.offset, len(broken) + 1)
        tree, warnings = parse_with_diagnostics(source)
        warning, = warnings
        self.assertEqual((warning.code, warning.start_offset), ("parser.parse_error", len(broken) + 1))
        _, error, retained = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((retained.name, retained.source_text), ("Y", following))
