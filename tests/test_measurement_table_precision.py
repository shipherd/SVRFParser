"""DFM GROW iteration counts, scalar diagnostics and field boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


LAYER = "LAYER W 1\n"
GROW = "DFM GROW W TARGETAREA .25 MINWIDTH .125 SPACE .5 STEP .01 ITERATIONS"
HEAD = LAYER + "Out = " + GROW + " "
COUNT = "semantic.grow.iterations"
RANGE = "semantic.directive.invalid_value"


def finding(src, code, site, severity="error"):
    start = src.rindex(site)
    return code, severity, start, start + len(site)


class MeasurementTablePrecisionTests(CrossParserChecks):
    def test_iteration_counts(self):
        cases = []
        for value, code in (
            ("0.99999999999999999", COUNT),
            ("9007199254740992.5", COUNT),
            ("(+ /* gap */ 20000000000000001e-16)", COUNT),
            ("(- (- // split\n 1.0000000000000001))", COUNT),
            ("- /* gap */ 0", COUNT),
            ("-1", COUNT),
            ("(3 / 2)", COUNT),
            ("1e309", RANGE),
            ("9" * 320, RANGE),
            ("(- /* gap */ 1e-400)", RANGE),
            ("(1e200 * 1e200)", RANGE),
            ("(1e-200 * 1e-200)", RANGE),
            ("(1 / 0)", "semantic.numeric.domain"),
            ("Missing", "semantic.reference.scalar_undefined"),
            ('""', "semantic.grow.property"),
        ):
            src = HEAD + value
            cases.append((src, [finding(src, code, value)]))
        for value in ("1", "1e300", "90071992547409930e-1", "+ // split\n 100e-2",
                      "(- (-2))", "(1.5 + .5)", "FLOOR(2.0000000000000001)", "$Count", '"Count"'):
            cases.append((HEAD + value, []))
        cases.append(("VARIABLE N ENVIRONMENT\n" + HEAD + "N", []))
        src = "VARIABLE N .5\n" + HEAD + "N"
        cases.append((src, [finding(src, COUNT, "N")]))
        for value in ("1e309", "1.0000000000000001"):
            cases.append(("#IFDEF F\n#IFNDEF F\n" + HEAD + value + "\n#ENDIF\n#ENDIF", []))
        check_matrix(self, cases, strict=True)

    def test_statement_boundaries(self):
        cases = []
        for gap in (" ", "\n"):
            cases.append((LAYER + "Out = AND " + GROW + gap + "2 W", []))
            for value, code in (("+ // split\r\n 1.0000000000000001", COUNT), ("(+1e400)", RANGE)):
                src = HEAD + value + gap + "PRECISION 0"
                cases.append((src, sorted([finding(src, code, value), finding(src, RANGE, "PRECISION 0")])))
        cases.append(("LAYER ITERATIONS 3\n" + HEAD + "2\nITERATIONS AND W", []))
        check_matrix(self, cases, strict=True)

    def test_recovery(self):
        cases = []
        for tail, token, following in (
            ("", "PRECISION", "\n"),
            ("", '"Next"', '\n"Next" = COPY W\n'),
            (" 2 7", "7", "\n"),
            (" 2 7", "7", " "),
            (" 2\nITERATIONS 3", "ITERATIONS", "\n"),
        ):
            broken = "Out = " + GROW + tail
            src = LAYER + broken + following + "PRECISION 0"
            cases.append((src, sorted([finding(src, "semantic.error_node", broken),
                                       finding(src, "parser.parse_error", token, "warning"),
                                       finding(src, RANGE, "PRECISION 0")])))
        check_matrix(self, cases)
