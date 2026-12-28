"""Exact integer references in layout precision ratios."""

from tests.parser_checks import CrossParserChecks, check_matrix


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"
PRIMARY = "LAYOUT PATH Db PREC "
SECONDARY = "LAYOUT PRIMARY2 Cell\nLAYOUT SYSTEM2 GDSII\nLAYOUT PATH2 Db PREC "


def case(src, site=None):
    if site is None:
        return src, []
    start = src.rindex(site)
    return src, [("semantic.directive.invalid_value", "error", start, start + len(site))]


class LayoutInputsVariablePrecision(CrossParserChecks):
    def test_precision_operands(self):
        check_matrix(self, [
            case(ROUNDED + PRIMARY + "Quota 7", "Quota"),
            case(ROUNDED + SECONDARY + "7 (Quota)", "(Quota)"),
            case(ROUNDED + "VARIABLE Factor Quota\n" + PRIMARY + "Factor 7", "Factor"),
            case(ROUNDED + PRIMARY + "7 (+Quota)", "(+Quota)"),
            case("VARIABLE Quota .5\n" + PRIMARY + "Quota 7", "Quota"),
            case("VARIABLE Quota 2.0\n" + SECONDARY + "Quota (Quota)"),
            case(ROUNDED + PRIMARY + "(Quota + 1) (Quota * 2)"),
            case(ROUNDED + PRIMARY + "Quota MAG Quota"),
            case("VARIABLE Quota .5\n" + PRIMARY + "Quota"),
            case("VARIABLE Quota ENVIRONMENT\n" + PRIMARY + "Quota (Quota)"),
            case("#IFDEF F\n" + ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n" + PRIMARY + "Quota 7"),
        ], strict=True)
