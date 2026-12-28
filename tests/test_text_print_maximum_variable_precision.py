"""Variable precision for warning counts; TEXT PRINT MAXIMUM takes literals or ALL."""

from tests.parser_checks import CrossParserChecks, check_matrix


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"


def case(declarations, counts, site=None):
    prefix = declarations + "LVS REPORT WARNINGS "
    src = prefix + counts
    if site is None:
        return src, []
    start = src.index(site, len(prefix))
    return src, [("semantic.directive.invalid_value", "error", start, start + len(site))]


class WarningCountVariablePrecision(CrossParserChecks):
    def test_warning_and_label_counts(self):
        check_matrix(self, [
            case(ROUNDED, "OPENS Quota ALL", "Quota"),
            case(ROUNDED, "SHORTS ALL Quota", "Quota"),
            case(ROUNDED + "VARIABLE MaxCount Quota\n", "MaxCount", "MaxCount"),
            case(ROUNDED, "GLOBAL NAMES ALL -(-Quota)", "-(-Quota)"),
            case("VARIABLE Quota 2.0\n", "OPENS Quota Quota"),
            case(ROUNDED, "OPENS (Quota + 1) (Quota * 2)"),
            case("VARIABLE Quota ENVIRONMENT\n", "SHORTS Quota Quota"),
            case("#IFDEF F\n" + ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n", "OPENS Quota"),
        ], strict=True)
