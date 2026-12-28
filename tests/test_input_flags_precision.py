"""Literal warning counts and ownership of the next layer operation."""

from tests.parser_checks import CrossParserChecks, check_matrix


INVALID = "semantic.directive.invalid_value"
HEAD = "FLAG OFFGRID YES MAXIMUM WARNINGS "
FRACTION = "1.00000000000000001"


class InputFlagsPrecisionTests(CrossParserChecks):
    def test_warning_counts(self):
        cases = []
        for shape in ("ACUTE", "ANGLED", "OFFGRID", "SKEW"):
            head = f"FLAG {shape} YES MAXIMUM WARNINGS "
            tail = (" LIST ALL" if shape in {"ACUTE", "SKEW"} else "") + "\nLAYER Kept 8"
            for field in ("ALL", "9007199254740993", "1e308", "90071992547409930e-1",
                          "+ /* sign */\n 1.2000e1"):
                cases.append((head + field + tail, []))
            for field in (FRACTION, "0.99999999999999999", "9007199254740992.5",
                          "+ // sign\r\n 90071992547409931e-1", "- /* sign */\n 2",
                          "0", "1e309", "+\n1e-500", "9" * 5000):
                cases.append((head + field + tail, [(INVALID, "error", len(head), len(head + field))]))
        check_matrix(self, cases, strict=True)

    def test_following_operations(self):
        cases = []
        row = HEAD + "+ // sign\n " + FRACTION
        for op in ("7 ANGLE > 2.5", "(4 OR 6) SIZE BY 1.5", "7 WITH WIDTH < 3.5", "7 NET pin",
                   "7 AREA > 2.5", "7 COPY", "AND 1 2", "NET AREA RATIO 1 2 > 3", "NET 7 pin",
                   "SIZE BY 1.5 7", "ANGLE > 2.5 7", "AREA > 2.5 7", "WITH WIDTH < 3.5 7",
                   "SIZE BY 1.5 COPY 7", "ANGLE > 2.5 7 AND 3", "NET 7 AREA"):
            cases.append((row + " " + op, [(INVALID, "error", len(HEAD), len(row))]))
            cases.append((HEAD + "ALL\n" + op, []))
        check_matrix(self, cases, strict=True)

    def test_recovery(self):
        strict, recovered = [], []
        # The count slot accepts a signed number or ALL, not a grouped expression.
        for field, site, op in (
            ("(2)", "(", ""), ("(+ // sign\n " + FRACTION + ")", "(", ""),
            ("+\n(2)", "+", ""), ("(+ 2", "(", ""), ("3 4", "4", ""),
            ("+", "+", "7 ANGLE > 2.5"), ("-", "-", "7 SIZE BY 1.5"),
            ("", "WARNINGS", "7 NET pin"), ("", "WARNINGS", "AND 1 2"),
            ("+\n3::", "+", "7 AREA > 2.5"), ("+\n3::", "+", "(4 OR 6) SIZE BY 1.5"),
        ):
            row = (HEAD + field).rstrip()
            start = row.rindex(site)
            for gap in (" ", " // next\r\n"):
                src = row + gap + (op + "\n" if op else "") + "FLAG SKEW YES MAXIMUM WARNINGS 0"
                strict.append((src, [("validation.parse_error", "error", start, start + len(site))]))
                recovered.append((src, [
                    ("parser.parse_error", "warning", start, start + len(site)),
                    (INVALID, "error", len(src) - 1, len(src)),
                    ("semantic.error_node", "error", 0, len(row)),
                ]))
        check_matrix(self, strict, strict=True)
        check_matrix(self, recovered)
