"""Integer literal precision and field boundaries in via reduction."""

from tests.parser_checks import CrossParserChecks, check_matrix


RES = "PEX REDUCE VIA RESISTANCE "
COUNT = RES + "STANDARD COUNT "
MINSTEP = RES + "FLEXIBLE MINSTEP "
INVALID = "semantic.directive.invalid_value"
FRACTION = "1.00000000000000001"


def case(prefix, field, code=None, tail=""):
    src = prefix + field + tail + "\nLAYER Kept 3"
    want = [(code, "error", len(prefix), len(prefix + field))] if code else []
    return src, want


class PexReduceViaPrecision(CrossParserChecks):
    def test_integer_literals(self):
        cases = []
        for prefix in (COUNT, MINSTEP):
            for field in (FRACTION, "0.99999999999999999", "100000000000000001e-17",
                          "9007199254740992.5", "(+ /* sign */\n" + FRACTION + ")",
                          "+\n(" + FRACTION + ")", "-\n(2)", "1e310", "1e-400",
                          "+\n(1e310)", "(-1e-400)", "9" * 5000):
                cases.append(case(prefix, field, INVALID, " BY NET Signal"))
            for field in ("10e-1", "9007199254740993", "(+2.5e1)", "+ // sign\n(1.0)"):
                cases.append(case(prefix, field))
        cases.extend([case(COUNT, "0e-400", INVALID), case(MINSTEP, "0e-400")])
        check_matrix(self, cases, strict=True)

    def test_scalar_checks_and_distance(self):
        cases = [
            case(COUNT, "2", tail=" DISTANCE " + FRACTION),
            case(RES + "FLEXIBLE DISTANCE " + FRACTION + " MINSTEP ", "0"),
            case("PEX REDUCE VIA CAPACITANCE STANDARD DISTANCE ", ".375"),
        ]
        for prefix in (COUNT, MINSTEP):
            cases.extend([
                case(prefix, "(10 * 0.1)"),
                case(prefix, "(5 / 2)", INVALID),
                case(prefix, "(3 / 0)", "semantic.numeric.domain"),
                case("VARIABLE amount .5\n" + prefix, "amount", INVALID),
                case("VARIABLE Count::limit 2\n" + prefix, "+\n(Count::limit)"),
                case("VARIABLE amount ENVIRONMENT\n" + prefix, "amount"),
                case(prefix, "missingLimit", "semantic.reference.scalar_undefined"),
            ])
        check_matrix(self, cases, strict=True)

    def test_malformed_fields_keep_following_directive(self):
        cases = []
        for prefix in (COUNT, MINSTEP):
            for partial, site in (("+\n(", "+"), ("(+ 1", "("), ("(+)", ")"),
                                  ("+\n()", ")"), ("(1 + ) BY NET Signal", ")"),
                                  ("+\namount::", "::")):
                broken = prefix + partial
                pos = broken.index(site, len(prefix))
                for gap in (" ", "\n"):
                    src = broken + gap + "PRECISION 0"
                    cases.append((src, [
                        ("parser.parse_error", "warning", pos, pos + len(site)),
                        (INVALID, "error", len(broken + gap), len(src)),
                        ("semantic.error_node", "error", 0, len(broken)),
                    ]))
        check_matrix(self, cases)
