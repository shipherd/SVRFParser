"""Exact BEVEL counts and recovery at DFM SIZE field boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


BEVEL = "Out = DFM SIZE 1 BY P BEVEL "
INVALID = "semantic.directive.invalid_value"


class DfmSizePrecision(CrossParserChecks):
    def test_counts(self):
        prefix = "VARIABLE Part 1.5\nVARIABLE Vary ENVIRONMENT\n" + BEVEL
        cases = []
        for code, values in (
            ("semantic.dfm_size.bevel", (
                "0", "-1", "0.99999999999999999", "9007199254740992.5",
                "((+ /* count */ 1.0000000000000001))", "+ // count\n100000000000000001e-17",
                "- /* outer */ -\n2.00000000000000001", "(3 / 2)", "Part",
            )),
            (INVALID, ("1e309", "- // count\n1e-500", "+((1e500))", "9" * 320,
                       "(1e300 * 1e300)", "(1e-300 / 1e300)")),
            ("semantic.numeric.domain", ("(1 / 0)", "SQRT(-1)")),
            ("semantic.reference.scalar_undefined", ("Missing",)),
            (None, ("1", "1.2300e2", "+ /* count */\n20e-1", "9007199254740993",
                    "1e300", "(1.5 + .5)", "CEIL(Part)", "Vary", "(Vary + 1)")),
        ):
            for value in values:
                row = prefix + value
                want = [(code, "error", len(prefix), len(row))] if code else []
                cases.append((row + " ALLOW 45 TRUNCATE .25", want))
        cases.extend([
            ("Out = DFM SIZE 1 BY .25 STEP P BEVEL 2", []),
            ("Out = DFM SIZE 1 BY P STEP 1.0000000000000001 TRUNCATE .125", []),
            ("LAYER ALLOW 3\nR {\n" + BEVEL + "2\nALLOW AND 1\n}", []),
            ("VARIABLE Q::N 2\n" + BEVEL + "Q::\nN", []),
            (BEVEL + "2\nALLOW\n45", []),
        ])
        for gap in (" ", "\n"):
            row = BEVEL + "+ // count\r\n 1.0000000000000001"
            src = row + gap + "PRECISION 0"
            cases.append((src, [
                ("semantic.dfm_size.bevel", "error", len(BEVEL), len(row)),
                (INVALID, "error", len(row) + 1, len(src)),
            ]))
        check_matrix(self, cases, strict=True)

    def test_recovery_before_directive(self):
        cases = []
        for tail, token in (
            ("(2 + 1", "("), ("+ /* count */ (2", "+"), ("\n((2", "("),
            ("+", "+"), ("Q::", "Q"), ("\nALLOW 45", "ALLOW"),
            ("2\nALLOW", "ALLOW"), ("2 ALLOW\n45.000000000000001", "ALLOW"),
            ("2\nALLOW 44", "ALLOW"),
        ):
            bad = BEVEL + tail
            start = bad.index(token, len(BEVEL))
            for gap in (("\n",) if tail == "Q::" else (" ", "\n")):
                src = bad + gap + "PRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", start, start + len(token)),
                    (INVALID, "error", len(bad) + 1, len(src)),
                    ("semantic.error_node", "error", 0, len(bad)),
                ]))
        check_matrix(self, cases)
