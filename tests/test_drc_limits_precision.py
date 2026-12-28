"""Exact literal counts and field boundaries for DRC limits."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_drc_limits import CELL, DENSITY, INVALID, LABELS, PRINT


HEADS = (CELL, LABELS, DENSITY, PRINT)
FRACTION = "1.00000000000000001"


def invalid_count(head, field):
    row = head + " " + field
    return row + "\nLAYER Kept 3", [(INVALID, "error", len(head) + 1, len(row))]


class DrcLimitsPrecision(CrossParserChecks):
    def test_rounded_fractions(self):
        fields = (
            FRACTION, "0.99999999999999999999", "100000000000000001e-17",
            "9007199254740992.5", "((" + FRACTION + "))",
            "(+ /* sign */\n" + FRACTION + ")", "+ // count\n(" + FRACTION + ")",
            "-\n(-" + FRACTION + ")",
        )
        cases = [invalid_count(head, field) for head in HEADS for field in fields]
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_minimum_and_scalar_results(self):
        cases = []
        for head in HEADS:
            for field in ("0", "-\n(0e-600)", "(2 - 2)"):
                cases.append(invalid_count(head, field) if head == CELL else (head + " " + field, []))
            cases.extend(invalid_count(head, field) for field in ("-\n1", "(3 / 2)"))
            for field in ("1.0", "100e-2", "+\n(0.1e1)", "9007199254740993", "(2 * 0.5)"):
                cases.append((head + " " + field + "\nLAYER Kept 3", []))
            cases.append(("VARIABLE Quota ENVIRONMENT\n" + head + " Quota + 1", []))
        check_matrix(self, cases, strict=True)

    def test_single_range_error(self):
        fields = ("1e310", "+\n(1e310)", "(-\n1e-400)", "9" * 5000)
        check_matrix(self, [invalid_count(head, field) for head in HEADS for field in fields], strict=True)

    def test_recovery_keeps_following_directive(self):
        cases = []
        for head in HEADS:
            for field, token in (("(+ 1", "("), ("+\n(", "+"), ("-\n(2 + )", ")"), ("+\n(1) 2", "2")):
                row = head + " " + field
                src = row + "\nPRECISION 0"
                pos = row.index(token, len(head))
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + 1),
                    (INVALID, "error", len(row) + 1, len(src)),
                    ("semantic.error_node", "error", 0, len(row)),
                ]))
        check_matrix(self, cases)
