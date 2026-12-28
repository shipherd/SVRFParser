"""Rounded scalar references in via reduction and fill models."""

from tests.parser_checks import CrossParserChecks, check_matrix


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"
RESISTANCE = "PEX REDUCE VIA RESISTANCE "
FILL = "LAYER Rail 8\nPEX FILL MODEL Rail "
INVALID = "semantic.directive.invalid_value"


class PexReduceViaVariablePrecision(CrossParserChecks):
    def test_variable_precision(self):
        cases = []
        for prefix in (RESISTANCE + "STANDARD COUNT ", RESISTANCE + "FLEXIBLE MINSTEP ",
                       FILL + ".25 .1 .2 "):
            for declarations, field in (
                (ROUNDED, "Quota"),
                (ROUNDED + "VARIABLE CopyQuota Quota\n", "CopyQuota"),
                (ROUNDED, "+Quota"),
                ("VARIABLE Quota .5\n", "Quota"),
            ):
                before = declarations + prefix
                src = before + field
                cases.append((src, [(INVALID, "error", len(before), len(src))]))
            cases.extend([
                ("VARIABLE Quota 1.0\n" + prefix + "Quota", []),
                (ROUNDED + prefix + "(Quota + 1)", []),
                ("VARIABLE Quota ENVIRONMENT\n" + prefix + "Quota", []),
                ("#IFDEF Gate\n" + ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n" + prefix + "Quota", []),
            ])
        cases.extend([
            (ROUNDED + RESISTANCE + "STANDARD DISTANCE Quota", []),
            (ROUNDED + FILL + ".25 Quota Quota 0", []),
        ])
        check_matrix(self, cases, strict=True)
