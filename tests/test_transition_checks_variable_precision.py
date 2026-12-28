"""Variable precision at the DFM TRANSITION report count."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_transition import HEAD, LAYERS, LEGACY


class TransitionChecksVariablePrecision(CrossParserChecks):
    def test_maximum(self):
        rounded = "VARIABLE Quota 1.00000000000000001\n"
        mixed = "#IFDEF Flag\n" + rounded + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n"
        cases = []
        for setup, field, invalid in (
            (rounded, "Quota", True),
            (rounded + "VARIABLE LimitN Quota\n", "LimitN", True),
            (rounded, "-(-Quota)", True),
            ("VARIABLE Quota 1.5\n", "Quota", True),
            ("VARIABLE Quota 1.0\n", "Quota", False),
            (rounded, "(Quota + 1)", False),
            ("VARIABLE Quota ENVIRONMENT\n", "Quota", False),
            (mixed, "Quota", False),
        ):
            prefix = LAYERS + setup + HEAD + LEGACY + " RDB db MAXIMUM "
            row = prefix + field
            want = [("semantic.transition.maximum", "error", len(prefix), len(row))] if invalid else []
            cases.append((row + " NOEMPTY", want))
        cases.append((LAYERS + rounded + HEAD + LEGACY.replace("SPACE1 1", "SPACE1 Quota"), []))
        check_matrix(self, cases, strict=True)
