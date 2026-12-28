"""Exact inductance return counts and ownership of the next statement."""

from tests.parser_checks import CrossParserChecks, check_matrix


RETURNS = "PEX INDUCTANCE MAX RETURNS "
FRACTION = "1.00000000000000001"
INVALID = "semantic.directive.invalid_value"


def diagnostic(src, site, code=INVALID, severity="error"):
    start = src.rindex(site)
    return code, severity, start, start + len(site)


class PexInductanceLimitsPrecisionTests(CrossParserChecks):
    def test_literal_counts(self):
        cases = []
        for field in (
            FRACTION, "(0.99999999999999999)", "100000000000000001e-17", "9007199254740992.5",
            "(+ /* sign */\n" + FRACTION + ")", "+ // split\n(" + FRACTION + ")", "-(-" + FRACTION + ")",
            "1e309", "(+1e-400)", "-\n1e400", "+\n(1e-500)", "9" * 5000, "0e-500",
        ):
            src = RETURNS + field + " PEX INDUCTANCE RANGE .25"
            cases.append((src, [diagnostic(src, field)]))
        for field in ("1.0", "10e-1", "+ // split\n(2.5e1)", "(- -3)", "9007199254740993", "1e308"):
            cases.append((RETURNS + field, []))
        check_matrix(self, cases, strict=True)

    def test_scalars_and_distances(self):
        cases = []
        for field in ("(5 / 2)", "(10 ^ 400)", "1e-250 * 1e-250"):
            src = RETURNS + field
            cases.append((src, [diagnostic(src, field)]))
        for field in ("(1.5 * 2)", "1\n+ 2", "CEIL(1.25)"):
            cases.append((RETURNS + field, []))
        cases.append(("VARIABLE countA ENVIRONMENT\n" + RETURNS + "(countA + 1)", []))
        src = "VARIABLE countA 1.5\n" + RETURNS + "countA"
        cases.append((src, [diagnostic(src, "countA")]))
        src = RETURNS + "unknownCount"
        cases.append((src, [diagnostic(src, "unknownCount", "semantic.reference.scalar_undefined")]))
        src = RETURNS + "(7 / 0)"
        cases.append((src, [diagnostic(src, "(7 / 0)", "semantic.numeric.domain")]))
        for command in ("PEX INDUCTANCE MINLENGTH ", "PEX INDUCTANCE RANGE "):
            for field in (".25", FRACTION, "+\n(.5)", "(5 / 2)", "0"):
                cases.append((command + field, []))
        check_matrix(self, cases, strict=True)

    def test_following_operations(self):
        cases = []
        for tail in (" AND 1 2", " 1 AND 2", "\n(1) AND 2"):
            cases.append((RETURNS + "+\n(2)" + tail, []))
            src = RETURNS + FRACTION + tail
            cases.append((src, [diagnostic(src, FRACTION)]))
        check_matrix(self, cases, strict=True)

    def test_malformed_count_keeps_next_limit(self):
        cases = []
        for field, site in (("+", "+"), ("+\n(", "+"), ("(+)", ")"), ("(3 *)", ")"),
                            ("2\n+", "2"), ("(1) 7", "7")):
            bad = RETURNS + field
            for gap in (" ", " // next\n"):
                src = bad + gap + RETURNS + "0"
                cases.append((src, sorted([
                    diagnostic(src, site, "parser.parse_error", "warning"),
                    diagnostic(src, bad, "semantic.error_node"),
                    diagnostic(src, "0"),
                ])))
        check_matrix(self, cases)
