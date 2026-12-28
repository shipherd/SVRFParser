"""Variable precision at SIZE BEVEL counts and SNAP grids."""

from tests.parser_checks import CrossParserChecks, check_matrix


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"
BEVEL = "semantic.size.bevel"
GRID = "semantic.drc.geometry_value"


def case(body, code=None, site=None):
    src = "LAYER M 1\n" + body
    if code is None:
        return src, []
    start = src.rindex(site)
    return src, [(code, "error", start, start + len(site))]


class SizingVariablePrecision(CrossParserChecks):
    def test_counts_and_grids(self):
        cases = [
            case(ROUNDED + "X = SNAP M 2 (+Quota)", GRID, "(+Quota)"),
            case(ROUNDED + "X = M SIZE BY 1 BEVEL -(-Quota)", BEVEL, "-(-Quota)"),
            case(ROUNDED + "X = SIZE M BY Quota TRUNCATE Quota"),
            case(ROUNDED + "X = MAGNIFY M BY Quota"),
        ]
        for field, code in (("X = SIZE M BY .25 BEVEL ", BEVEL), ("X = SNAP M ", GRID)):
            cases.extend([
                case(ROUNDED + field + "Quota", code, "Quota"),
                case(ROUNDED + "VARIABLE CountX Quota\n" + field + "CountX", code, "CountX"),
                case("VARIABLE Quota 1.5\n" + field + "Quota", code, "Quota"),
                case("VARIABLE Quota 2.0\n" + field + "Quota"),
                case(ROUNDED + field + "(Quota + 1)"),
                case("VARIABLE Quota ENVIRONMENT\n" + field + "Quota"),
                case("#IFDEF Mode\n" + ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n" + field + "Quota"),
            ])
        check_matrix(self, cases, strict=True)
