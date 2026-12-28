"""PEX exception severity must be integral even through variable aliases."""

from tests.parser_checks import CrossParserChecks


class PexExceptionVariableTests(CrossParserChecks):
    def test_fractional_severity_through_variables(self):
        setting = "PEX EXCEPTION SEVERITY CHECK_INVALID_VALUES "
        definitions = "VARIABLE Grade 1.00000000000000001\nVARIABLE Rank Grade\n"
        for field in ("Grade", "+Rank"):
            with self.subTest(field=field):
                self.check(definitions + setting + field, "semantic.directive.invalid_value", field)

        self.check("VARIABLE Grade 1.0\n" + setting + "Grade")
        self.check("VARIABLE Grade ENVIRONMENT\n" + setting + "Grade")
        self.check(definitions + setting + "Grade + 1")

    def test_rejected_severity_does_not_downgrade_mapping_error(self):
        src = ("VARIABLE Grade 1.00000000000000001\nLAYER RouteLo 21\n"
               "PEX MAP REQUIRED RouteLo\nPEX EXCEPTION SEVERITY LVS_REQUIRED_MODEL_LAYER Grade")
        site = src.rindex("RouteLo")
        self.check_diagnostics(src, [
            ("semantic.directive.invalid_value", "error", src.rindex("Grade"), len(src)),
            ("semantic.pex.required_mapping", "error", site, site + len("RouteLo")),
        ], strict=False)
