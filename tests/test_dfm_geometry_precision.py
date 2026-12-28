"""Exact circle vertex counts and DFM distribution modes."""

from tests.parser_checks import CrossParserChecks, check_matrix


PREFIX = "LAYER Sheet 1\nRims = DFM OR EDGE Sheet\nVARIABLE Part 2.5\nOut = DFM "
CIRCLE = PREFIX + "CIRCLE GENERATE Sheet "
STRIPE = PREFIX + "STRIPE Sheet .25 .5 VERTICAL DISTRIBUTE "
SEGMENT = PREFIX + "SEGMENT (Rims) .25 .5 DISTRIBUTE "
VERTICES = "semantic.dfm_circle.vertices"
MODE = "semantic.dfm_geometry.distribute"
INVALID = "semantic.directive.invalid_value"
FIELDS = ((CIRCLE, VERTICES), (STRIPE, MODE), (SEGMENT, MODE))


def case(head, field, code=None):
    src = head + field
    return src, [(code, "error", len(head), len(src))] if code else []


class DfmGeometryPrecision(CrossParserChecks):
    def test_integer_boundaries(self):
        cases = [
            case(CIRCLE, "0", VERTICES),
            case(CIRCLE, "1"),
            case(CIRCLE, "9007199254740992.5", VERTICES),
            case(CIRCLE, "90071992547409930e-1"),
            case(CIRCLE, "1e300"),
            case(STRIPE, "1"),
            case(SEGMENT, "1", MODE),
            (PREFIX + "SEGMENT Rims 2.5", []),
        ]
        for head in (STRIPE, SEGMENT):
            cases.extend((case(head, "- /* sign */ 0.0"), case(head, "6"), case(head, "7", MODE)))
        for head, code in FIELDS:
            for field in ("2.0000000000000001", "((5.9999999999999999))", "(+ /* 3 */ 60000000000000001e-16)",
                          "- (- // split\n 2.0000000000000001)", "-1", "Part", "(5 / 2)"):
                cases.append(case(head, field, code))
            for field in ("(+ /* 2.5 */ 60.00e-1)", "FLOOR(2.0000000000000001)", "($Choice + 1)"):
                cases.append(case(head, field))
        check_matrix(self, cases, strict=True)

    def test_scalar_errors_reported_once(self):
        cases = []
        for head, _ in FIELDS:
            for field in ("1e309", "(- /* split */ 1e-400)", "(1e200 * 1e200)", "(1e-200 * 1e-200)"):
                cases.append(case(head, field, INVALID))
            cases.append(case(head, "(1 / 0)", "semantic.numeric.domain"))
            cases.append(case(head, "Missing", "semantic.reference.scalar_undefined"))
        check_matrix(self, cases, strict=True)

    def test_following_directive(self):
        cases = []
        for head, code in FIELDS:
            for gap in (" ", "\n"):
                src, want = case(head, "+ // split\r\n 6.0000000000000001", code)
                following = "PRECISION 0"
                start = len(src) + len(gap)
                want.append((INVALID, "error", start, start + len(following)))
                cases.append((src + gap + following, want))
        check_matrix(self, cases, strict=True)
