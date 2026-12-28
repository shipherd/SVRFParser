"""Variable precision in PEX slot counts and TICER degrees."""

from tests.parser_checks import CrossParserChecks, check_matrix


COUNT = "PEX SLOTS HANDLING COUNT_THRESHOLD "
TICER = "PEX REDUCE TICER "
INVALID = "semantic.directive.invalid_value"


class PexSlotsVariablePrecisionTests(CrossParserChecks):
    def test_integer_operands_and_real_options(self):
        cases = []
        for head, whole in ((COUNT, "1"), (TICER + "3.5 MAXDEG ", "6")):
            rounded = f"VARIABLE Quota {whole}.00000000000000001\n"
            exact = f"VARIABLE Quota {whole}.0\n"
            for definitions, field in (
                (rounded, "Quota"),
                (rounded + "VARIABLE CopyQuota Quota\n", "CopyQuota"),
                (rounded, "-(-Quota)"),
                (f"VARIABLE Quota {whole}.5\n", "Quota"),
            ):
                prefix = definitions + head
                src = prefix + field
                cases.append((src, [(INVALID, "error", len(prefix), len(src))]))

            mixed = "#IFDEF Pick\n" + rounded + "#ELSE\n" + exact + "#ENDIF\n"
            cases.extend([
                (exact + head + "Quota", []),
                (rounded + head + "(Quota + 1)", []),
                ("VARIABLE Quota ENVIRONMENT\n" + head + "Quota", []),
                (mixed + head + "Quota", []),
            ])

        real = "VARIABLE RatioQ 0.99999999999999999\n"
        cases.extend([
            (real + COUNT + "2 AREA_RATIO RatioQ SHAPE_FACTOR RatioQ", []),
            (real + TICER + "RatioQ PORTMERGE RatioQ MAXDEG 6", []),
        ])
        check_matrix(self, cases, strict=True)
