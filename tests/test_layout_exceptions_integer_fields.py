"""Severity levels require integers, but exception database magnification does not."""

from tests.parser_checks import CrossParserChecks, check_matrix


LEVEL = "semantic.layout_exception.level"
FRACTION = "7.00000000000000001"


def severity(field, code=None, *, prefix=""):
    head = prefix + "LAYOUT INPUT EXCEPTION SEVERITY LAYER_OVER_BUMP "
    src = head + field
    return src, [(code, "error", len(head), len(src))] if code else []


class LayoutExceptionsIntegerFields(CrossParserChecks):
    def test_severity(self):
        variable = f"VARIABLE LevelN {FRACTION}\n"
        check_matrix(self, [
            severity(FRACTION, LEVEL),
            severity("6.99999999999999999", LEVEL),
            severity("LevelN", LEVEL, prefix=variable),
            severity("-NegN", LEVEL, prefix=variable + "VARIABLE NegN -LevelN\n"),
            severity("0"),
            severity("7"),
            severity("LevelN", prefix="VARIABLE LevelN 70e-1\n"),
            severity("8", LEVEL),
            severity("6.5", LEVEL),
            severity("(LevelN + 0)", prefix=variable),
            severity("(13 / 2)", LEVEL),
            severity("LevelN", prefix="VARIABLE LevelN ENVIRONMENT\n"),
            severity("MissingN", "semantic.reference.scalar_undefined"),
            ('LAYOUT INPUT EXCEPTION RDB "events.rdb" MAG 1.5', []),
        ], strict=True)
