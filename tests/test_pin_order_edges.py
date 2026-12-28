"""Statement ownership after PEX PIN ORDER."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "PEX PIN ORDER"


class PinOrderEdges(CrossParserChecks):
    def test_text_after_layout(self):
        body = HEAD + " LaYoUt"
        for gap in (" ", "\n", " // next\r\n\r\n  "):
            for tail in ("TEXT DEPTH ALL", "TEXT LAYER 7", "Text Print User", "TEXT\nPRINT MAXIMUM 5",
                         "TEXT 1 2", "TEXT -0.5 +3"):
                with self.subTest(gap=gap, tail=tail):
                    src = body + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    order, text = tree.statements
                    mode, = order.arguments
                    self.assertEqual((mode.kind, mode.end_offset), ("LAYOUT", len(body)))
                    self.assertEqual((order.source_text, text.source_text), (body, tail))
                    self.assertEqual(text.start_offset, len(body + gap))

    def test_erase_before_another_statement(self):
        rows = ["VARIABLE dx 2", HEAD + " LAYOUT", "TEXT dx -3", "TEXT DEPTH 2"]
        src = "\n".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([n.source_text for n in tree.statements], rows)

    def test_other_modes_and_following_commands(self):
        for choice, tail in (
            ("SOURCE", "TEXT DEPTH 2"),
            ("SOURCE ALLPINS", "TEXT PRINT ALL"),
            ('FILE "F" NOXREF ALLPINS', "TEXT LAYER 3"),
            ("LAYOUT", 'LAYOUT TEXT "A" 1 2 3'),
            ("SOURCE", 'LAYOUT\nTEXT FILE "F"'),
            ("LAYOUT", "TEXT::A = COPY 1"),
        ):
            with self.subTest(choice=choice, tail=tail):
                body = HEAD + " " + choice
                tree, _ = self.trees(body + "\n" + tail)
                self.assertEqual([n.source_text for n in tree.statements], [body, tail])

    def test_missing_mode_preserves_layout_text(self):
        for tail in ('LAYOUT TEXT "A" 1 2 3', "LAYOUT\nTEXT 4 1 2 3", 'LAYOUT\nTEXT FILE "F"'):
            with self.subTest(tail=tail):
                src = HEAD + "\n" + tail
                self.check(src, "validation.parse_error", "LAYOUT")
                tree, _ = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (HEAD, tail))
