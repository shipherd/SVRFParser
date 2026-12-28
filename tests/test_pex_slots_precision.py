"""Exact slot counts and statement boundaries around numeric fields."""

from tests.parser_checks import CrossParserChecks, check_matrix


SLOTS = "PEX SLOTS HANDLING "
COUNT = SLOTS + "COUNT_THRESHOLD "
INVALID = "semantic.directive.invalid_value"
FRACTION = "1.00000000000000001"


def error(src, site, code=INVALID):
    start = src.rindex(site)
    return code, "error", start, start + len(site)


class PexSlotsPrecisionTests(CrossParserChecks):
    def test_count_literals_and_range(self):
        cases = []
        for field in (
            FRACTION, "0.99999999999999999", "9007199254740992.5", "100000000000000001e-17",
            "((+" + FRACTION + "))", "+ // sign\r\n (" + FRACTION + ")",
            "-\n-" + FRACTION, "(-(- /* sign */\n" + FRACTION + "))",
            "-\n(2)", "1e310", "-\n1e-400", "(+\n1e310)", "9" * 5000,
            "1e300 * 1e300", "(1e-300 / 1e300)", "MAX(1, 1e500)",
        ):
            src = COUNT + field + " AREA_RATIO .375 SHAPE_FACTOR .25 " + SLOTS + "OFF"
            cases.append((src, [error(src, field)]))
        for field in ("0", "-\n0.0", "0e-500", "9007199254740993", "90071992547409930e-1",
                      "+\n(20e-1)", "-\n-2", "1e308", "(1.5) * 2", "FLOOR(" + FRACTION + ")"):
            cases.append((COUNT + field, []))
        check_matrix(self, cases, strict=True)

    def test_scalars_and_real_options(self):
        cases = [
            ("VARIABLE nSlot ENVIRONMENT\n" + COUNT + "(nSlot + 1)", []),
            ("VARIABLE nSlot 2\n" + COUNT + "+\nnSlot", []),
            ("LAYER M 1\n" + SLOTS + "M COUNT_THRESHOLD 0 AREA_RATIO .25 SHAPE_FACTOR " + FRACTION, []),
            (COUNT + "2 AREA_RATIO 0.99999999999999999 SHAPE_FACTOR (3 / 2)", []),
        ]
        src = ("#DEFINE active\n#IFNDEF active\n" + COUNT + "1e310\n#ELSE\n"
               "LAYER M 1\n" + SLOTS + "M COUNT_THRESHOLD " + FRACTION + "\n#ENDIF")
        cases.append((src, [error(src, FRACTION)]))
        for field, site, code in (
            ("nSlot", "nSlot", INVALID), ("(5 / 2)", "(5 / 2)", INVALID),
            ("(1 / 0)", "(1 / 0)", "semantic.numeric.domain"),
            ("missingCount", "missingCount", "semantic.reference.scalar_undefined"),
            ("2 AREA_RATIO 1.25", "1.25", INVALID),
        ):
            src = "VARIABLE nSlot 1.5\n" + COUNT + field
            cases.append((src, [error(src, site, code)]))
        check_matrix(self, cases, strict=True)

    def test_following_statements(self):
        cases = []
        field = "+\n(" + FRACTION + ")"
        for following in ("AND 3 5", "7 ANGLE > 2.5", "7 AREA > 1", "(4 OR 6) SIZE BY 1.5", "7 WITH LENGTH > 2.5",
                          "7 NET pin", "NET AREA RATIO 1 2 > 3", "AREA_RATIO = COPY 2", SLOTS + "OFF"):
            src = COUNT + field + " " + following
            cases.append((src, [error(src, field)]))
        check_matrix(self, cases, strict=True)

    def test_recovery_keeps_next_count(self):
        cases = []
        for partial, site in (("+", "+"), ("(1", "("), ("+\n(", "+"), ("(+)", ")"),
                              ("+\n(3 + ) AREA_RATIO .25", ")"), ("2 AREA_RATIO (1 *)", ")")):
            broken = COUNT + partial
            start = broken.rindex(site)
            for gap in (" ", "\n", " AND 3 5\n", " NET AREA RATIO 1 2 > 3\n", " 7 ANGLE > 2.5\n"):
                src = broken + gap + COUNT + "-2"
                cases.append((src, [
                    ("parser.parse_error", "warning", start, start + len(site)),
                    error(src, "-2"),
                    error(src, broken, "semantic.error_node"),
                ]))
        check_matrix(self, cases)
