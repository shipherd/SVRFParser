"""Exact integer text attributes and ownership of adjacent fields."""

from tests.parser_checks import CrossParserChecks, check_matrix


PREFIX = "LAYOUT PROPERTY TEXT "
INVALID = "semantic.directive.invalid_value"
FRACTION = "1.00000000000000001"


def attribute(field, *, invalid=False, following="LAYER Kept 3"):
    body = PREFIX + field
    errors = [(INVALID, "error", len(PREFIX), len(body))] if invalid else []
    return body + " " + following, errors


class LayoutPropertyTextPrecision(CrossParserChecks):
    def test_exact_positive_integer(self):
        bad = (FRACTION, "0.99999999999999999999", "100000000000000001e-17",
               "9007199254740992.1", "0", "1e-400", "1e310")
        good = ("1", "1.0", ".24E2", "100000000000000000e-17", "9007199254740993.0")
        cases = []
        for sign in ("", "+", "+ /* sign */\n"):
            cases.extend(attribute(sign + value, invalid=True) for value in bad)
            cases.extend(attribute(sign + value) for value in good)
        cases.extend(attribute("- // sign\n" + value, invalid=True) for value in ("1", "1e-400", "1e310"))
        cases.append(attribute("9" * 5000, invalid=True))
        cases.append(attribute("0" * 5000 + "1"))
        check_matrix(self, cases, strict=True)

    def test_following_operations(self):
        cases = []
        for following in ("AND 2 > 1", "AND 2 // wrap\n> 1", "AND (2)\n> 1", "(2) AND 3",
                          "3 AND > 1", "X = AREA 3 > " + FRACTION, PREFIX + 'OASIS "' + FRACTION + '"'):
            cases.append(attribute("+\n10e-1", following=following))
            cases.append(attribute(FRACTION, invalid=True, following=following))
            cases.append(attribute("+ // sign\n1e310", invalid=True, following=following))
        check_matrix(self, cases, strict=True)

    def test_malformed_fields_keep_next_statement(self):
        cases = []
        for field, site in (("(7)", "("), ("(+" + FRACTION + ")", "("), ("+\n(7)", "+"),
                            ("(+ 1", "("), ("+\n(", "+"), ("-", "-"), ("7 + 1", "+"), ("7 extra", "extra")):
            body = PREFIX + field
            start = body.index(site, len(PREFIX))
            for gap in (" ", "\n", " AND 2\n> 1\n"):
                src = body + gap + "PRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", start, start + len(site)),
                    (INVALID, "error", len(body + gap), len(src)),
                    ("semantic.error_node", "error", 0, len(body)),
                ]))
        check_matrix(self, cases)
