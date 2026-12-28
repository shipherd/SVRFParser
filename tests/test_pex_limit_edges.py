"""Literal precision and statement ownership for netlist limits."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


UNIT = "PEX NETLIST CAPACITANCE UNIT"
WRAP = "PEX NETLIST LINEWRAP"


class PexLimitEdgeTests(CrossParserChecks):
    def test_extra_count_before_net_ratio(self):
        row = WRAP + " NO 7"
        tail = "NET AREA RATIO 3 4 > 0"
        src = row + " " + tail
        self.check(src, "validation.parse_error", "7")
        tree, _ = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))

    def test_exact_literals(self):
        for head, field in (
            (WRAP, "79.9999999999999999"),
            (WRAP, "(80.0000000000000001)"),
            (WRAP, "+ 810000000000000001e-16"),
            (UNIT, "1.00000000000000001"),
            (UNIT, "+ /* split */ 9.99999999999999999e-13"),
        ):
            with self.subTest(head=head, field=field):
                self.check(f"{head} {field}", "semantic.directive.invalid_value", field)
        for row in (WRAP + " 8000e-2", WRAP + " (.8100E+2)", UNIT + " + /* split */ 100.00e-14"):
            self.check(row)

    def test_bad_unit_keeps_postfix_input(self):
        for field in ("+", "3u", "pH", "1e-12 pF"):
            row = f"{UNIT} {field}"
            for gap, tail in ((" ", "7 AREA < 2"), ("\n", "7 COPY"), (" ", "7 WITH WIDTH < 2")):
                with self.subTest(field=field, tail=tail):
                    src = row + gap + tail
                    self.check(src, "validation.parse_error", field.split()[-1])
                    tree, _ = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
