"""Exact warning and label counts, scalar evaluation and field recovery."""

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "LVS REPORT WARNINGS "
INVALID = "semantic.directive.invalid_value"
FRACTION = "1.00000000000000001"


def case(fields, site=None, code=INVALID, *, prefix=""):
    src = prefix + HEAD + fields + "\nLAYER Kept 3"
    if site is None:
        return src, []
    start = src.rindex(site, len(prefix + HEAD))
    return src, [(code, "error", start, start + len(site))]


class ReportWarningsPrecision(CrossParserChecks):
    def test_warning_and_label_counts(self):
        cases = []
        for field in (FRACTION, "0.99999999999999999", "100000000000000001e-17",
                      "1e-400", "1e310", "9" * 5000):
            for template in ("{} ALL", "ALL {}", "OPENS {} SHORTS 2", "GLOBAL NAMES 2 {}"):
                cases.append(case(template.format(field), field))
        cases.extend([
            case("0e-500 10e-1"),
            case("OPENS 0 ALL SHORTS 9007199254740993.0 1.25e2"),
            case("OPENS ALL 0e-500", "0e-500"),
            case("PROPERTY ACCESS 3 1e310", "1e310"),
        ])
        check_matrix(self, cases, strict=True)

    def test_signed_groups(self):
        cases = []
        for field in ("(" + FRACTION + ")", "+\n" + FRACTION, "(+ /* sign */\n" + FRACTION + ")",
                      "+ // split\r\n(" + FRACTION + ")", "-(-" + FRACTION + ")",
                      "-\n1e-400", "+\n(1e310)", "-\n(1)"):
            cases.append(case("SHORTS " + field + " ALL", field))
            cases.append(case("OPENS ALL " + field, field))
        cases.extend([
            case("SHORTS +\n(0) (-\n(-2))"),
            case("GLOBAL NAMES ALL (+\n10e-1)\nOPENS -(-2)"),
        ])
        check_matrix(self, cases, strict=True)

    def test_scalar_counts(self):
        check_matrix(self, [
            case("OPENS 1 - 1 (1.5 * 2)"),
            case("SHORTS 1 + OPENS", prefix="VARIABLE OPENS 2\n"),
            case("SHORTS 1\n+ (3) GLOBAL NAMES ALL +\n(2)"),
            case("SHORTS (3 / 2)", "(3 / 2)"),
            case("GLOBAL NAMES ALL LimitN", "LimitN", prefix="VARIABLE LimitN 0.5\n"),
            case("OPENS LimitN LimitN", prefix="VARIABLE LimitN ENVIRONMENT\n"),
            case("SHORTS $LimitN ($LimitN + 1)"),
            case("OPENS MissingN", "MissingN", "semantic.reference.scalar_undefined"),
            case("SHORTS ALL (1 / 0)", "(1 / 0)", "semantic.numeric.domain"),
            case("OPENS (1e308 * 10)", "(1e308 * 10)"),
            case("SHORTS ALL (1 + 1e-400)", "(1 + 1e-400)"),
        ], strict=True)

    def test_independent_count_diagnostics(self):
        cases = []
        labels = "(+\n1e310)"
        following = "PRECISION 0"
        for gap in (" ", "\n"):
            src = HEAD + "OPENS " + FRACTION + " " + labels + gap + following
            cases.append((src, [(INVALID, "error", src.index(f), src.index(f) + len(f))
                                for f in (FRACTION, labels, following)]))
        check_matrix(self, cases, strict=True)

    def test_recovery_keeps_following_directive(self):
        cases = []
        for fields, token in (("OPENS", "OPENS"), ("OPENS +", "+"), ("SHORTS ALL -", "-"),
                              ("OPENS 2 +", "2"), ("SHORTS 3\n+", "3"), ("OPENS 4 +\n(", "4"),
                              ("SHORTS 1 (2 + )", ")"), ("GLOBAL NAMES (+\n2", "("),
                              ("OPENS ALL +\n(", "(")):
            broken = HEAD + fields
            pos = broken.rindex(token)
            for gap in (" ", " // next\n"):
                src = broken + gap + "PRECISION 0"
                cases.append((src, [
                    ("parser.parse_error", "warning", pos, pos + len(token)),
                    (INVALID, "error", src.index("PRECISION"), len(src)),
                    ("semantic.error_node", "error", 0, len(broken)),
                ]))
        check_matrix(self, cases)
