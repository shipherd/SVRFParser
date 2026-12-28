"""Exact RDB MAXIMUM counts and field boundaries in DFM TRANSITION."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_transition import HEAD, LAYERS, LEGACY, MODERN, SPEC


REPORT = " RDB db MAXIMUM"
FRACTION = "1.00000000000000001"
MAXIMUM = "semantic.transition.maximum"
INVALID = "semantic.directive.invalid_value"


class TransitionChecksPrecision(CrossParserChecks):
    def test_maximum_counts(self):
        cases = []
        for setup, fields in (("", LEGACY), (SPEC + "\n", MODERN)):
            prefix = LAYERS + setup + "VARIABLE Part 1.5\nVARIABLE Live ENVIRONMENT\n" + HEAD + fields + REPORT + " "
            for code, values in (
                (MAXIMUM, (
                    FRACTION, "0.99999999999999999", "9007199254740992.5", "100000000000000001e-17",
                    "((+ /* count */ " + FRACTION + "))", "+ // count\n(" + FRACTION + ")",
                    "-\n(-" + FRACTION + ")", "1e310", "- // count\n1e-400", "+\n(1e310)", "9" * 320,
                    "-\n(2)", "-1.5", "(3 / 2)", "Part",
                )),
                (None, (
                    "ALL", "0", "-0", "0e-500", "10e-1", "1.25e2", "9007199254740993", "1e300",
                    "+\n(2.0)", "-\n(-2)", "(Part * 2)", "Live", "(Live + 1)",
                )),
            ):
                for value in values:
                    row = prefix + value
                    want = [(code, "error", len(prefix), len(row))] if code else []
                    cases.append((row + " NOEMPTY\nLAYER Kept 5", want))
        check_matrix(self, cases, strict=True)

    def test_real_fields_and_following_directive(self):
        fields = LEGACY.replace("SPACE1 1", "SPACE1 " + FRACTION).replace("ENC2 0", "ENC2 .25")
        prefix = LAYERS + HEAD + fields + REPORT + " "
        cases = [(prefix + "ALL WINDOW " + FRACTION + " STEP .5\nPRECISION 1000", [])]
        for gap in (" ", "\n"):
            row = prefix + "+\n" + FRACTION
            src = row + gap + "PRECISION 0"
            cases.append((src, [
                (INVALID, "error", len(row) + len(gap), len(src)),
                (MAXIMUM, "error", len(prefix), len(row)),
            ]))
        check_matrix(self, cases, strict=True)

    def test_malformed_maximum_keeps_directive(self):
        cases = []
        for sign in ("", " +", " -"):
            for gap in (" ", " /* count */ ", " // count\n"):
                broken = LAYERS + HEAD + LEGACY + REPORT + sign
                src = broken + gap + "PRECISION 0"
                pos = src.index("PRECISION")
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + len("PRECISION")),
                    (INVALID, "error", pos, len(src)),
                    ("semantic.error_node", "error", len(LAYERS), len(broken)),
                ]))
        for tail in ("", " (", " (+ 1", " +\n("):
            broken = LAYERS + HEAD + LEGACY + REPORT + tail
            src = broken + "\nPRECISION 0"
            token = "(" if tail else "PRECISION"
            pos = src.index(token)
            cases.append((src, [
                ("parser.parse_error", "warning", pos, pos + len(token)),
                (INVALID, "error", len(broken) + 1, len(src)),
                ("semantic.error_node", "error", len(LAYERS), len(broken)),
            ]))
        check_matrix(self, cases)
