"""Range checks for positional and mode-specific LVS gate tolerances."""

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "LVS RECOGNIZE GATES TOLERANCE M Gain "
INVALID = "semantic.directive.invalid_value"


def case(prefix, value, code=None):
    start = len(prefix)
    want = [(code, "error", start, start + len(value))] if code else []
    return prefix + value + " LAYOUT", want


class GateToleranceRangeTests(CrossParserChecks):
    def test_signed_literals(self):
        cases = []
        for mode in ("", "SERIES ", "SERIES 1 PARALLEL "):
            prefix = HEAD + mode
            cases.extend(case(prefix, value) for value in ("+1.25", "-0", "0e-999", "1e-300"))
            cases.extend(case(prefix, value, INVALID) for value in (
                "-.25", "1e999", "-1e999", "+1e-999", "-1e-999"))
        check_matrix(self, cases, strict=True)

    def test_variables_and_expressions(self):
        known = "VARIABLE Tol 2\n" + HEAD
        unknown = "VARIABLE Tol ENVIRONMENT\n" + HEAD
        check_matrix(self, [
            case(unknown, "Tol"),
            case(unknown + "SERIES ", "(Tol - 1)"),
            case(HEAD, "MissingTol", "semantic.reference.scalar_undefined"),
            case(known, "(Tol / 4)"),
            case(known, "(Tol - 3)", INVALID),
            case(known + "PARALLEL ", "(Tol * 1e308)", INVALID),
            case(HEAD, "1e-300 * 1e-300", INVALID),
            case(HEAD, "(1 + 1e999)", INVALID),
            case(HEAD, "1 / 0", "semantic.numeric.domain"),
        ], strict=True)
