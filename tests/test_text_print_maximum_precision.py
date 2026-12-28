"""Exact transcript counts, overflow destinations and field boundaries."""

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "TEXT PRINT MAXIMUM"
PREFIX = HEAD + " "
INVALID = "semantic.directive.invalid_value"
FRACTION = "1.00000000000000001"


def count_case(field, suffix="", *, invalid=False):
    row = PREFIX + field
    want = [(INVALID, "error", len(PREFIX), len(row))] if invalid else []
    return row + suffix + "\nTEXT PRINT USER", want


class TextPrintMaximumPrecisionTests(CrossParserChecks):
    def test_counts(self):
        valid = ("ALL", "1", "9007199254740993", "90071992547409930e-1", "1e308",
                 "+ /* split */\n .1200e2", "0" * 5000 + "1")
        invalid = ("0", "-\n2", "1.25", FRACTION, "0.99999999999999999", "9007199254740992.5",
                   "+ // split\r\n 100000000000000001e-17", "+ /* split */\n" + FRACTION,
                   "1e309", "-\n1e-500", "9" * 5000)
        cases = [count_case(field) for field in valid]
        cases.extend(count_case(field, invalid=True) for field in invalid)
        check_matrix(self, cases, strict=True)

    def test_plain_overflow(self):
        cases = []
        for suffix in (" OVERFLOW Sink", " OVERFLOW 1e309", " OVERFLOW " + FRACTION,
                       " OVERFLOW Out", " OVERFLOW Out ALL OVERFLOW And-Log"):
            cases.extend(count_case(field, suffix) for field in ("ALL", "+\n0e-500", "-0.0"))
            cases.extend(count_case(field, suffix, invalid=True)
                         for field in (FRACTION, "+\n1e-500", "1e309"))
        for mode in ("ALL", "HCELL_ONLY", "PRIMARY_ONLY"):
            cases.append(count_case("0", " OVERFLOW Sink " + mode, invalid=True))
        check_matrix(self, cases, strict=True)

    def test_following_operations(self):
        cases = []
        for op in ("1 AREA > 2", "(1) WITH WIDTH < 3", "1 SIZE BY 2", "(1) AND 2", "(1) AND 2 3", "1 VERTEX > 2"):
            cases.append(count_case("+\n" + FRACTION, " " + op, invalid=True))
            cases.append(count_case("0", " OVERFLOW Sink " + op))
            cases.append((HEAD + "\n" + op + "\nTEXT PRINT USER",
                          [("semantic.directive.missing_argument", "error", 0, len(HEAD))]))
        for op in ("AREA 1 > " + FRACTION, "AND 1 2", "SIZE 1 BY 2", "OVERFLOW = COPY 1"):
            cases.append(count_case("+\n2", " " + op))
        check_matrix(self, cases, strict=True)

    def test_malformed_fields(self):
        cases = []
        for field, token, gap in (("+", "+", " // split\n"), ("-", "-", ""), ("+\nALL", "+", " "),
                                  ("(" + FRACTION + ")", "(", "\n"), ("(+\n2", "(", " "),
                                  ("+", "+", "\n(1) WITH WIDTH < 3\n"),
                                  ("1 OVERFLOW ( 1 AND 2 )", "(", "\n"), ("1 OVERFLOW Log::", "::", " ")):
            row = PREFIX + field
            src = row + gap + "PRECISION 0"
            pos = row.index(token, len(PREFIX))
            cases.append((src, [
                ("parser.parse_error", "warning", pos, pos + len(token)),
                (INVALID, "error", len(row + gap), len(src)),
                ("semantic.error_node", "error", 0, len(row)),
            ]))
        check_matrix(self, cases)
