"""Exact literal checks and statement boundaries for DFM RECTANGLES RESGRID."""

from tests.parser_checks import CrossParserChecks, check_matrix


_MAX = "X = DFM RECTANGLES 1 MAX RESGRID"
_ARRAY = "X = DFM RECTANGLES 1 .125 .25 .5 RESGRID"
_GRID = "semantic.dfm_rectangles.resgrid"
_RANGE = "semantic.directive.invalid_value"


def _case(src, *errors):
    def diagnostic(code, site):
        start = src.rindex(site)
        return code, "error", start, start + len(site)
    return src, sorted(diagnostic(*error) for error in errors)


class DfmRectanglesPrecision(CrossParserChecks):
    def test_literal_axes(self):
        x = "+ // 7.5\r\n 1.00000000000000001"
        y = "(- /* 4 */ - (9007199254740992.5))"
        split = "+}\n# 3.5\ntvf::VERBATIM {90071992547409931e-1"
        cases = [
            _case(_MAX + " " + x + " " + y + " NOWARN\nPRECISION 100", (_GRID, x), (_GRID, y)),
            _case(_ARRAY + " 2 ((.99999999999999999))", (_GRID, "((.99999999999999999))")),
            _case("#!tvf\ntvf::VERBATIM {" + _MAX + " " + split + " 2}", (_GRID, split)),
            _case(_ARRAY + " 1.20e1 90071992547409930e-1 OFFSET .125 .25"),
            _case(_MAX + " 9007199254740993 1e300 MINSIZE .25 .5 REPEAT .125 FILTERY .75"),
            _case(_MAX + " + /* .5 */ 2.0 (+ // 1.5\n .003e3)"),
            _case(_ARRAY + "\nPRECISION 100"),
        ]
        check_matrix(self, cases, strict=True)

    def test_range_and_scalar_checks(self):
        cases = [
            _case(_ARRAY + " 1e400 (+ 1e-400)", (_RANGE, "1e400"), (_RANGE, "(+ 1e-400)")),
            _case(_MAX + " (1e200*1e200) 2", (_RANGE, "(1e200*1e200)")),
            _case(_MAX + " -1 0", (_GRID, "-1"), (_GRID, "0")),
            _case(_MAX + " (3/2) (1/0)", (_GRID, "(3/2)"), ("semantic.numeric.domain", "(1/0)")),
            _case(_ARRAY + " 3 -1 (.5 + .5)"),
            _case(_MAX + " ceil(.25) max(2,3)"),
            _case("VARIABLE G 1.5\n" + _MAX + " 2 G", (_GRID, "G")),
            _case("VARIABLE G ENVIRONMENT\n" + _MAX + " G (G + 1)"),
            _case("VARIABLE Q::G 2\n" + _MAX + " Q::\nG 3"),
            _case("VARIABLE PRECISION::G 2\n" + _MAX + " 1 PRECISION::G NOWARN"),
            _case("VARIABLE Q::PRECISION 2\n" + _MAX + " 1 Q::\nPRECISION NOWARN"),
        ]
        check_matrix(self, cases, strict=True)

    def test_recovery_before_directive(self):
        cases = []
        for tail, gap, site in (("1", " ", "PRECISION"), ("1", "\n", "PRECISION"),
                                ("+", " // missing\n", "+"), ("1 Q::", "\n", "Q")):
            broken = _MAX + " " + tail
            src = broken + gap + "PRECISION 0"
            start = src.index(site, len(_MAX))
            cases.append((src, sorted([
                ("parser.parse_error", "warning", start, start + len(site)),
                ("semantic.error_node", "error", 0, len(broken)),
                (_RANGE, "error", len(broken + gap), len(src)),
            ])))
        check_matrix(self, cases)
