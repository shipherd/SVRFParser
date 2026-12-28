"""Range checks for bounded PEX density parameters."""

from tests.parser_checks import CrossParserChecks


class PexDensityRangeTests(CrossParserChecks):
    prefix = "LAYER Shield 18\nVARIABLE gain 1e198\nPEX DENSITY Shield "

    def test_overflow_in_density_fractions(self):
        for field, value in (("ESTIMATE", "1e999"), ("CONTEXT", "(gain * gain)"),
                             ("WINDOW 7 5", "(9e190 * 9e190)")):
            with self.subTest(field=field):
                self.check(self.prefix + field + " " + value, "semantic.directive.invalid_value", value)

    def test_density_endpoints_and_other_diagnostics(self):
        for field in ("ESTIMATE 0", "CONTEXT 1", "WINDOW 9 6 1"):
            self.check(self.prefix + field)
        self.check(self.prefix + "ESTIMATE Missing", "semantic.reference.scalar_undefined", "Missing")
        self.check(self.prefix + "CONTEXT (2 / 0)", "semantic.numeric.domain", "(2 / 0)")
