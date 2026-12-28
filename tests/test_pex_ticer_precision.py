"""Exact MAXDEG literals and recovery at TICER field boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


TICER = "PEX REDUCE TICER "
DEGREE = TICER + "3.5 MAXDEG "
INVALID = "semantic.directive.invalid_value"
FRACTION = "6.00000000000000001"


def degree_case(field, code=None, prefix=""):
    start = len(prefix + DEGREE)
    src = prefix + DEGREE + field + "\nLAYER Kept 3"
    return src, [(code, "error", start, start + len(field))] if code else []


class PexTicerPrecision(CrossParserChecks):
    def test_inexact_and_out_of_range_literals(self):
        fields = (
            FRACTION, "1.99999999999999999", "12.0000000000000001", "600000000000000001e-17",
            "((" + FRACTION + "))", "(+ /* sign */\n" + FRACTION + ")", "+\n(" + FRACTION + ")",
            "-\n(-" + FRACTION + ")", "1e310", "1e-400", "+1e310", "-\n(1e310)", "(+\n1e-400)",
            "(1e310 + 2)", "(2 + 1e-400)", "(1e300 * 1e300)", "1", "13", "-\n(6)",
        )
        check_matrix(self, [degree_case(field, INVALID) for field in fields], strict=True)

    def test_valid_forms_and_real_fields(self):
        cases = [degree_case(field) for field in (
            "2.0", "120e-1", ".6e1", "+\n(12)", "-\n(-2)", "(3 * 2)", "AUTO",
        )]
        cases.extend((TICER + tail + "\nLAYER Kept 3", []) for tail in (
            "NO", "MAXDEG AUTO", "2.5 MAXDEG", "2.5 PORTMERGE MAXDEG AUTO",
            FRACTION + " PORTMERGE .125 MAXDEG 4", ".25 PORTMERGE " + FRACTION + " MAXDEG 4",
        ))
        check_matrix(self, cases, strict=True)

    def test_scalar_checks(self):
        prefix = "VARIABLE Deg 5\n"
        check_matrix(self, [
            degree_case("Deg + 2", prefix=prefix),
            degree_case("(Deg / 2)", INVALID, prefix),
            degree_case("Deg * 3", INVALID, prefix),
            degree_case("+\n(Deg)", prefix="VARIABLE Deg ENVIRONMENT\n"),
            degree_case("MissingDeg", "semantic.reference.scalar_undefined"),
            degree_case("(5 / 0)", "semantic.numeric.domain"),
        ], strict=True)

    def test_malformed_degree_keeps_following_directive(self):
        cases = []
        for partial, token in (("+", "+"), ("(+ 4", "("), ("+\n(", "+"), ("(+)", ")"),
                               ("+\n(4 + )", ")"), ("(+) GLOBAL", ")")):
            broken = DEGREE + partial
            pos = broken.rindex(token)
            for gap in (" ", "\n"):
                src = broken + gap + "PRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + 1),
                    (INVALID, "error", len(broken + gap), len(src)),
                    ("semantic.error_node", "error", 0, len(broken)),
                ]))
        check_matrix(self, cases)
