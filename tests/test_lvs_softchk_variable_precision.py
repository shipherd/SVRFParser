"""Integer precision of variable-backed SOFTCHK result limits."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_lvs_softchk_precision import COUNT_ERROR, LIMIT, case


class LvsSoftchkVariablePrecisionTests(CrossParserChecks):
    def test_result_limit(self):
        rounded = "VARIABLE Quota 1.00000000000000001\n"
        mixed = "#IFDEF MODE\n" + rounded + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n"
        check_matrix(self, [
            case(rounded + LIMIT, "Quota", COUNT_ERROR),
            case(rounded + "VARIABLE CapN Quota\n" + LIMIT, "CapN", COUNT_ERROR),
            case(rounded + LIMIT, "-(-Quota)", COUNT_ERROR),
            case("VARIABLE Quota 1.5\n" + LIMIT, "Quota", COUNT_ERROR),
            case("VARIABLE Quota 1.0\n" + LIMIT, "Quota"),
            case(rounded + LIMIT, "Quota + 1"),
            case("VARIABLE Quota 1.5\n" + LIMIT, "Quota * 2"),
            case("VARIABLE Quota ENVIRONMENT\n" + LIMIT, "Quota"),
            case(mixed + LIMIT, "Quota"),
        ], strict=True)
