"""Exact count operands for coupling capacitance reports."""

from tests.parser_checks import CrossParserChecks


REPORT = "PEX REPORT COUPLING CAPACITANCE trial "


class PexReportReferenceCases(CrossParserChecks):
    def test_fractional_counts_rounded_to_integers(self):
        for setup, value in (
            ("", "2000000000.00000001"),
            ("", "(+6.0000000000000001)"),
            ("VARIABLE Quota 6.0000000000000001\nVARIABLE CapLimit Quota\n", "CapLimit"),
        ):
            with self.subTest(value=value):
                self.check(setup + REPORT + "NUMBER " + value, "semantic.directive.invalid_value", value)

    def test_whole_counts_and_fractional_thresholds(self):
        self.check(REPORT + "NUMBER 2000000000.00 THRESHOLD 6.0000000000000001")
        self.check("VARIABLE Quota 600e-2\n" + REPORT + "NUMBER Quota")
