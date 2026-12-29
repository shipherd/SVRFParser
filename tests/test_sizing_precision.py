"""Exact SIZE BEVEL counts and ownership of adjacent statements."""

from tests.parser_checks import CrossParserChecks, check_matrix


BEVEL = "semantic.size.bevel"
RANGE = "semantic.directive.invalid_value"
PREFIX = "LAYER M 1\n"
FRACTION = "1.00000000000000001"


class SizingPrecision(CrossParserChecks):
    def test_bevel_counts(self):
        cases = []
        for form in ("SIZE M", "M SIZE"):
            prefix = PREFIX + "VARIABLE Part .5\nVARIABLE N ENVIRONMENT\nX = " + form + " BY .25 BEVEL "
            for code, values in (
                (BEVEL, (FRACTION, "0.99999999999999999", "9007199254740992.5",
                         "((+ /* count */ " + FRACTION + "))", "+ // count\r\n100000000000000001e-17",
                         "- (-\n" + FRACTION + ")", "-\n(2)", "0", "Part", "(3 / 2)")),
                (RANGE, ("1e310", "- // count\n(1e-400)", "9" * 5000, "(1e300 * 1e300)")),
                ("semantic.numeric.domain", ("(1 / 0)",)),
                ("semantic.numeric.arity", ("ABS(1, 2)",)),
                ("semantic.reference.scalar_undefined", ("Missing",)),
                (None, ("1", "2.000", "100e-2", "9007199254740993", "1e300", "+\n(2.0)",
                        "(Part * 2)", "CEIL(Part)", "N", "(N + 1)")),
            ):
                for value in values:
                    row = prefix + value
                    want = [(code, "error", len(prefix), len(row))] if code else []
                    cases.append((row + " ALLOW 45 TRUNCATE .125\nLAYER K 2", want))
        check_matrix(self, cases, strict=True)

    def test_real_fields_and_following_statements(self):
        prefix = PREFIX + "X = SIZE M BY "
        tail = " INSIDE OF M STEP .25 TRUNCATE .5 MAXANGLE 100.5"
        # V2 checks DBU multiples as written, not verified Calibre rounding behavior.
        cases = [
            (prefix + FRACTION + tail,
             [("semantic.size.precision", "error", len(prefix), len(prefix) + len(FRACTION))]),
            (prefix + "1.00100000000000000" + tail, []),
            (PREFIX + "X = M SIZE BEVEL\n2 BY .5\nPRECISION 1000", []),
            (PREFIX + "X = SIZE M BY 1 BEVEL\n(2) OR M", []),
            (PREFIX + "VARIABLE Q::N 2\nX = SIZE M BY 1 BEVEL Q::\nN\nALLOW\n45", []),
            (PREFIX + "VARIABLE PRECISION 2\nX = SIZE M BY 1 BEVEL PRECISION PRECISION 1000", []),
            (PREFIX + "LAYER ALLOW 2\nR {\nX = SIZE M BY 1 BEVEL 2\nALLOW AND M\n}", []),
            (PREFIX + "LAYER BEVEL 2\nR {\nX = M SIZE BY 1\nBEVEL AND M\n}", []),
        ]
        for gap in (" ", "\n"):
            prefix = PREFIX + "X = M SIZE BY 1 BEVEL "
            row = prefix + "+\n(" + FRACTION + ")"
            src = row + gap + "PRECISION 0"
            cases.append((src, [
                (RANGE, "error", len(row) + 1, len(src)),
                (BEVEL, "error", len(prefix), len(row)),
            ]))
        check_matrix(self, cases, strict=True)

    def test_malformed_bevel_keeps_directive(self):
        cases = []
        prefix = "X = SIZE M BY 1 BEVEL "
        for tail, site in (
            ("(", "("), ("(+ 1", "("), ("+\n(", "("), ("(\n1", "("), ("(1 + )", ")"), ("ABS(2", "ABS"),
            ("+", "+"), ("Q::", "Q"), ("\nALLOW 45", "ALLOW"), ("+ ALLOW 45", "+"),
            ("2 BEVEL 3", "BEVEL"), ('"bad"', '"bad"'),
            ("2 ALLOW", "ALLOW"), ("2\nALLOW 44", "ALLOW"), ("2 ALLOW\n45.000000000000001", "ALLOW"),
        ):
            bad = PREFIX + prefix + tail
            pos = bad.index(site, len(PREFIX) + len(prefix))
            for gap in (" ", "\n"):
                src = bad + gap + "PRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + len(site)),
                    (RANGE, "error", len(bad) + 1, len(src)),
                    ("semantic.error_node", "error", len(PREFIX), len(bad)),
                ]))
        check_matrix(self, cases)

    def test_missing_count_keeps_rule_output(self):
        cases = []
        prefix = PREFIX + "R {\n"
        for tail, site, following in ((" +", "+", "COPY M"), (" Q::", "Q", "COPY M"), ("", "M", "M AND M")):
            bad = prefix + "X = M SIZE BY 1 BEVEL" + tail
            src = bad + "\n" + following + "\n}"
            pos = src.index(site, bad.index("BEVEL"))
            cases.append((src, [
                ("parser.parse_error", "warning", pos, pos + len(site)),
                ("semantic.error_node", "error", len(prefix), len(bad)),
            ]))
        check_matrix(self, cases)
