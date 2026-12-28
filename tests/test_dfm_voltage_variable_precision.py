"""Variable precision for the integer axes of DFM RECTANGLES."""

from tests.parser_checks import CrossParserChecks, check_matrix


def _grid_error(src, site):
    start = src.rindex(site)
    return src, [("semantic.dfm_rectangles.resgrid", "error", start, start + len(site))]


class DfmVariablePrecisionTests(CrossParserChecks):
    def test_resgrid_variables(self):
        rounded = "VARIABLE Quota 1.00000000000000001\n"
        grid = "X = DFM RECTANGLES 1 MAX RESGRID "
        check_matrix(self, [
            _grid_error(rounded + grid + "Quota 2", "Quota"),
            _grid_error(rounded + "VARIABLE Other Quota\n" + grid + "2 Other", "Other"),
            _grid_error(rounded + grid + "+(Quota) 2", "+(Quota)"),
            _grid_error("VARIABLE Quota 1.5\n" + grid + "2 Quota", "Quota"),
            ("VARIABLE Quota 1.0\n" + grid + "Quota 2", []),
            (rounded + grid + "(Quota + 1) 2", []),
            ("VARIABLE Quota ENVIRONMENT\n" + grid + "2 Quota", []),
            ("#IFDEF Flag\n" + rounded + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n" + grid + "Quota 2", []),
            (rounded + "X = DFM RECTANGLES 1 Quota .25 .5 OFFSET Quota", []),
        ], strict=True)
