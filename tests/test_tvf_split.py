"""Literal TVF functions retain their logical text and physical locations."""

from svrf_parser import parse, parse_with_diagnostics
from svrf_parser.exceptions import LexerError
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks


def script(*parts, sep="\n"):
    return "#!tvf\n" + sep.join("tvf::VERBATIM {" + part + "}" for part in parts)


class TvfSplitTests(CrossParserChecks):
    def test_logical_lexing_and_physical_ranges(self):
        cases = (
            ("/*", "LAYER Hidden 8", "*/"),
            ("LITHO", "FILE Filter [", "variable -x | $A", "]"),
            ("PEX NETLIST", "POSTPROCESS [ echo ok", "", " | extra ]"),
            ("LAYER Base 2", "PEX", "THICKNESS Base EQN [", " K = 1 << 2 | 4", "]"),
            ("#ENCRYPT", "LAYER Metal 1", "X = COPY Metal", "#ENDCRYPT"),
            ("#DECRYPT", "opaque | text", "#ENDCRYPT"),
            ("#ENCRYPT\nLAYER A 1", "LAYER B 2\n#ENDCRYPT"),
        )
        for parts in cases:
            with self.subTest(parts=parts):
                parts = (*parts, "LAYER Kept 3")
                text = script(*parts, sep="; # */ ] | \u03bc\r\n::")
                tree, _ = self.trees(text)
                wrapper, = tree.statements
                direct = parse("\n".join(parts), strict=True)
                self.assertEqual(len(wrapper.body), len(direct.statements))
                for actual, expected in zip(wrapper.body, direct.statements):
                    self.assertTrue(actual.structurally_equal(expected))
                last = wrapper.body[-1]
                self.assertEqual((last.name, last.start_offset, last.source_text),
                                 ("KEPT", text.index("LAYER Kept"), "LAYER Kept 3"))

    def test_protected_body_retains_physical_diagnostic_sites(self):
        for opening in ("#ENCRYPT", "#DECRYPT"):
            text = script(opening, "LAYER M 1", "Y = COPY Missing", "#ENDCRYPT", "LAYER N 2",
                          sep="; # noise \u03bc\r\n::")
            tree, _ = self.trees(text)
            block, layer = tree.statements[0].body
            self.assertEqual((block.parse_status, block.content, layer.name),
                             ("plaintext", "LAYER M 1\nY = COPY Missing", "N"))
            use = block.body[1]
            self.assertEqual((use.source_text, use.line, use.col), ("Y = COPY Missing", 4, 18))
            self.check(text, "semantic.reference.undefined", "Missing")

    def test_protected_body_stops_at_dynamic_command(self):
        text = script("#ENCRYPT", "LAYER M 1") + "\npackage require Extension\ntvf::VERBATIM {#ENDCRYPT}"
        tree, issues = parse_with_diagnostics(text)
        wrapper, = tree.statements
        self.assertEqual(wrapper.parse_status, "partial")
        self.assertEqual(wrapper.body[0].content, "LAYER M 1")
        self.assertEqual([(d.code, d.start_offset) for d in issues], [
            ("parser.encrypted.unterminated", text.index("#ENCRYPT")),
            ("parser.tvf.opaque_tcl", text.index("package")),
        ])

    def test_opaque_body_and_following_layer(self):
        parts = ("[/*", "# note\r\nINCLUDE IgnoreMe\n$arg | [list 1]", "*/]")
        text = script("LAYER P 2", "TVF FUNCTION ComputeQ " + parts[0], *parts[1:], "LAYER Q 3")
        tree, _ = self.trees(text)
        recovered, diagnostics = parse_with_diagnostics(text)
        self.assertEqual(diagnostics, [])
        self.assertTrue(tree.structurally_equal(recovered))
        wrapper, = tree.statements
        self.assertEqual((wrapper.parse_status, wrapper.content), ("literal", text))
        before, func, after = wrapper.body
        self.assertEqual((before.name, after.name), ("P", "Q"))
        self.assertEqual(func.arguments, ["ComputeQ", "\n".join(parts)])
        start, end = text.index("TVF FUNCTION"), text.index("*/]") + 3
        self.assertEqual((func.start_offset, func.end_offset, func.source_text),
                         (start, end, text[start:end]))
        self.assertEqual((func.line, func.col, func.end_line, func.end_col), (3, 16, 7, 19))
        self.assertEqual((after.line, after.col, after.start_offset), (8, 16, text.index("LAYER Q")))

    def test_split_header_and_delimiters(self):
        for nl in ("\r", "\n", "\r\n"):
            with self.subTest(nl=nl):
                parts = ("[", "/*\u03bc", "", "*/", "]")
                text = script("TVF", "FUNCTION EDGE", '"a b"', *parts[:-1],
                              parts[-1] + " LAYER R 4", sep="; # */] outside \u03bc" + nl)
                tree, _ = self.trees(text)
                func, layer = tree.statements[0].body
                self.assertEqual(func.arguments, ["EDGE", "a b", "\n".join(parts)])
                self.assertEqual((func.end_offset, func.end_line, func.end_col),
                                 (text.rindex("]") + 1, 9, 17))
                self.assertEqual((layer.name, layer.line, layer.col, layer.start_offset),
                                 ("R", 9, 18, text.index("LAYER R")))

    def test_multiple_bodies_on_one_line(self):
        text = script("TVF FUNCTION TVF [/*", "*/] TVF FUNCTION B1 [/* \u03bc",
                      "*/] LAYER S 5", sep="; ::")
        tree, _ = self.trees(text)
        first, second, layer = tree.statements[0].body
        self.assertEqual(first.arguments, ["TVF", "[/*\n*/]"])
        self.assertEqual(second.arguments, ["B1", "[/* \u03bc\n*/]"])
        self.assertEqual((layer.line, layer.col), (2, text.index("LAYER S") - text.index("\n")))

    def test_unterminated_function_points_at_physical_opening(self):
        head = 'TVF FUNCTION EDGE "Q\u03bc" '
        for text in (head + "[/*", head + "[/**/", head + "[/*\r\nLAYER Hidden 8",
                     script(head, "[", "/*\u03bc", "*/", sep="; # \u03bc\r\n::")):
            opening = text.index("[")
            for strict in (False, True):
                with self.subTest(text=text, strict=strict):
                    self.check_diagnostics(text, [("validation.lexer_error", "error", opening, opening)], strict)

    def test_empty_function_requires_comment_delimiters(self):
        head = "TVF FUNCTION EmptyQ "
        tree, _ = self.trees(head + "[/**/]")
        self.assertEqual(tree.statements[0].arguments, ["EmptyQ", "[/**/]"])
        self.check(head + "[]", "validation.parse_error", "[")

    def test_unterminated_function_prevents_partial_plaintext_recovery(self):
        for suffix in ("[/*", "[/*\nLAYER Hidden 8", "[/**/"):
            payload = "LAYER PrefixQ 1\nTVF FUNCTION BlockQ " + suffix
            with self.subTest(suffix=suffix):
                with self.assertRaises(LexerError) as caught:
                    Lexer(payload, recover_invalid=True)
                self.assertEqual(caught.exception.width, 0)
                text = "#ENCRYPT\n" + payload + "\n#ENDCRYPT\nLAYER Kept 3"
                tree, _ = self.trees(text)
                protected, layer = tree.statements
                self.assertEqual((protected.parse_status, protected.body, layer.name), ("opaque", [], "KEPT"))
                self.check(text)

    def test_completed_prefix_stops_at_dynamic_tail(self):
        prefix = script("TVF FUNCTION ERROR TestQ [/*", "*/]", "LAYER S 5")
        text = prefix + "\nset x 1\ntvf::VERBATIM {LAYER T 6}"
        tree, diagnostics = parse_with_diagnostics(text)
        wrapper, = tree.statements
        func, layer = wrapper.body
        self.assertEqual((wrapper.parse_status, layer.name), ("partial", "S"))
        self.assertEqual(func.arguments, ["ERROR", "TestQ", "[/*\n*/]"])
        warning, = diagnostics
        self.assertEqual((warning.code, warning.start_offset), ("parser.tvf.opaque_tcl", text.index("set")))

    def test_unclosed_body_cannot_cross_nonliteral_command(self):
        prefix = script("TVF FUNCTION A1 [/*")
        for boundary in ("set x 1", "tvf::VERBATIM $x", "tvf::VERBATIM {x} extra",
                         "# continued\\", "tvf::VERBATIM {x\\\ny}", "tvf::VERBATIM {"):
            text = prefix + "\n" + boundary + "\ntvf::VERBATIM {*/]}"
            for strict in (False, True):
                with self.subTest(boundary=boundary, strict=strict):
                    with self.assertRaises(LexerError) as caught:
                        parse(text, strict=strict)
                    self.assertEqual((caught.exception.line, caught.exception.col),
                                     (2, text.index("[") - text.index("\n")))

    def test_error_after_split_is_physical(self):
        text = script("TVF FUNCTION A1 [/*", "\u03bc */] |", sep="; ")
        self.check(text, "validation.lexer_error", "|")
        with self.assertRaises(LexerError) as caught:
            parse(text, strict=True)
        self.assertEqual((caught.exception.line, caught.exception.col),
                         (2, text.index("|") - text.index("\n")))
