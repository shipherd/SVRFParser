"""Variable precision in DFM FILL scalar options."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_dfm_fill_precision import FILL, SPEC, VERSION, field_case


class DfmFillVariablePrecisionTests(CrossParserChecks):
    def test_version_and_envelope(self):
        rounded = "VARIABLE Quota 1.00000000000000001\n"
        mixed = "#IFDEF F\n" + rounded + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n"
        cases = [
            field_case(defs + SPEC + FILL + "VERSION ", field, " COMPRESS", code)
            for defs, field, code in (
                (rounded, "Quota", VERSION),
                (rounded + "VARIABLE CopyQuota Quota\n", "CopyQuota", VERSION),
                (rounded, "+Quota", VERSION),
                ("VARIABLE Quota -1.00000000000000001\n", "-Quota", VERSION),
                ("VARIABLE Quota 2\n", "Quota", None),
                ("VARIABLE Quota 1.5\n", "Quota", VERSION),
                (rounded, "(Quota + 0)", None),
                ("VARIABLE Quota ENVIRONMENT\n", "Quota", None),
                (mixed, "Quota", None),
            )
        ]
        cases.append((rounded + SPEC + FILL + "ENVELOPE Quota", []))
        check_matrix(self, cases, strict=True)
