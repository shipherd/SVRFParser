"""Operand boundaries for DFM reports."""

from tests.parser_checks import CrossParserChecks


class HistogramBoundaries(CrossParserChecks):
    prefix = "LAYER Wire 2\nDFM HISTOGRAM out Wire PROPERTY metric BINS "

    def test_bins_takes_one_expression(self):
        for extra in ("4", "Wire"):
            with self.subTest(extra=extra):
                self.check(self.prefix + "8 " + extra, "validation.parse_error", extra)

    def test_bins_preserves_options_and_following_statements(self):
        for gap in (" ", "\n"):
            with self.subTest(gap=gap):
                src = self.prefix + "(6 + 2) MAX 12" + gap + "Tail = COPY Wire"
                self.check(src)
                tree, _ = self.trees(src)
                _, report, tail = tree.statements
                self.assertEqual([m.kind for m in report.modifiers], ["PROPERTY", "BINS", "MAX"])
                self.assertEqual(tail.name, "TAIL")
