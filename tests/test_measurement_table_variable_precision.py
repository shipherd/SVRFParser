"""Variable precision in growth iterations and measurement count bounds."""

from tests.parser_checks import CrossParserChecks, check_matrix


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"
ALIAS = ROUNDED + "VARIABLE LimitN Quota\n"
GROW = "DFM GROW M TARGETAREA Quota MINWIDTH .125 SPACE .5 STEP .01 ITERATIONS "


def case(expr, code=None, site=None, *, variables=ROUNDED):
    src = "LAYER M 1\n" + variables + "X = " + expr
    if code is None:
        return src, []
    start = src.rindex(site)
    return src, [(code, "error", start, start + len(site))]


class MeasurementTableVariablePrecisionTests(CrossParserChecks):
    def test_integer_operands(self):
        mixed = "#IFDEF F\n" + ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n"
        check_matrix(self, [
            case(GROW + "Quota", "semantic.grow.iterations", "Quota"),
            case(GROW + "LimitN", "semantic.grow.iterations", "LimitN", variables=ALIAS),
            case(GROW + "(Quota + 1)"),
            case(GROW + "2"),
            case("VERTEX M > Quota <= 1", "semantic.polygon_selection.count", "> Quota"),
            case("DONUT M == +Quota", "semantic.polygon_selection.count", "== +Quota"),
            case("WITH NEIGHBOR M >= LimitN SPACE < Quota", "semantic.neighbor.count", ">= LimitN",
                 variables=ALIAS),
            case("M WITH EDGE (ANGLE M == 0) <= Quota", "semantic.with_edge.count", "<= Quota"),
            case("VERTEX M > Quota <= 1", "semantic.polygon_selection.interval", "<= 1",
                 variables="VARIABLE Quota 1.0\n"),
            case("VERTEX M == (Quota + 1)"),
            case("VERTEX M == Quota", variables="VARIABLE Quota ENVIRONMENT\n"),
            case("VERTEX M == Quota", variables=mixed),
            case("WITH NEIGHBOR M > 1 SPACE < Quota"),
            case("AREA M >= Quota"),
        ], strict=True)
