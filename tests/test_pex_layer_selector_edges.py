"""Layer selectors and adjacent statements in PEX resistance controls."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEADS = ("PEX RESISTANCE BAR VIA", "PEX RESISTANCE OPEN LAYER")


class PexResistanceLayerSelectorEdgesTests(CrossParserChecks):
    def test_keyword_names_and_directive(self):
        names = ('Mask', 'AREA::Top', 'AND:7', 'PEX::Cut', '"LAYER"')
        tail = 'MASK SVDB DIRECTORY "Db" CCI'
        for head in HEADS:
            with self.subTest(head=head):
                body = head + " " + " ".join(names)
                control, kept = self.trees(body + " " + tail)[0].statements
                self.assertEqual((control.source_text, kept.source_text), (body, tail))
                self.assertEqual(tuple(arg.source_text for arg in control.arguments), names)
                self.check("LAYER Mask 17\n" + head + " Mask")

    def test_operand_ownership(self):
        for head in HEADS:
            body = head + " Feed"
            for tail in ("X AREA > 1", "(X) PERIMETER < 4", "X WITH WIDTH > 1",
                         "X AND > 2", "AND X > 2", "AND X LAYER::Y", "X AND Y CONNECTED",
                         "X INSIDE EDGE Y", "INSIDE EDGE X Y", "X SIZE BY 1", "X COPY",
                         'X NET "N"', "NOT AREA X > 1", "X NOT AREA > 1"):
                with self.subTest(head=head, tail=tail):
                    control, kept = self.trees(body + " " + tail)[0].statements
                    self.assertEqual((control.source_text, kept.source_text), (body, tail))

    def test_missing_or_incomplete_selector_preserves_statement(self):
        for head in HEADS:
            for suffix, site, tail in (("", "MASK", 'MASK SVDB DIRECTORY "Db" CCI'),
                                       ("", "X", "X AREA > 1"), ("", "(", "(X) PERIMETER < 4"),
                                       ("", "X", "X AND Y CONNECTED"),
                                       (" lib::", "::", "X WITH WIDTH > 1"),
                                       (" lib::", "::", "LAYER Next 11")):
                with self.subTest(head=head, suffix=suffix, tail=tail):
                    body = head + suffix
                    src = body + " " + tail
                    self.check(src, "validation.parse_error", site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual(len(diagnostics), 1)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, tail))
