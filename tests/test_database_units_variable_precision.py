"""Variable spelling affects integer ratios but not single real scales."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_database_units_precision import HEADS, INVALID, FRACTION
from tests.test_text_controls import DEPTH_HEADS


def case(prefix, row, code=None, site=None, tail=""):
    start = len(prefix) + 1
    src = prefix + "\n" + row + tail
    if site:
        start += row.rindex(site)
    return src, [(code, "error", start, start + len(site or row))] if code else []


class VariablePrecision(CrossParserChecks):
    def test_scales_and_integer_ratios(self):
        rounded = "VARIABLE Factor " + FRACTION
        cases = []
        for head in HEADS:
            for name in ("Factor", "$Factor", '"Factor"'):
                cases.append(case(rounded, head + " " + name))
                for args in (name + " 2", "2 " + name):
                    cases.append(case(rounded, head + " " + args, INVALID))
            for value in ("0.99999999999999999999", "100000000000000001e-17", "9007199254740992.5"):
                cases.append(case("VARIABLE Factor " + value, head + " Factor 2", INVALID))
            cases.extend([
                case("VARIABLE Factor -" + FRACTION, head + " Factor", INVALID),
                case(rounded + "\nVARIABLE Negated -Factor\nVARIABLE Restored -Negated",
                     head + " Restored 2", INVALID),
                case(rounded + "\nVARIABLE OutputScale Factor + 0", head + " OutputScale 2"),
                case("VARIABLE Factor 10e-1", head + " Factor 2"),
                case("VARIABLE Factor ENVIRONMENT", head + " Factor 2"),
            ])
        check_matrix(self, cases, strict=True)

    def test_grid_consumer(self):
        following = "\nout = SIZE 1 BY 0.005"
        check_matrix(self, [
            case("VARIABLE Factor " + FRACTION, "PRECISION Factor 100", INVALID, tail=following),
            case("VARIABLE Factor 100.00000000000000001", "PRECISION Factor" + following,
                 "semantic.size.precision", "0.005"),
        ], strict=True)

    def test_conditional_integrality(self):
        cases = []
        for left, right, code in ((FRACTION, "1", None), ("1", FRACTION, None),
                                  (FRACTION, "0.99999999999999999999", INVALID)):
            prefix = f"#IFDEF Mode\nVARIABLE Factor {left}\n#ELSE\nVARIABLE Factor {right}\n#ENDIF"
            cases.append(case(prefix, "PRECISION Factor 2", code))
            cases.append(case(prefix + "\n#IFDEF Mode", "PRECISION Factor 2",
                              INVALID if left == FRACTION else None, tail="\n#ENDIF"))
        check_matrix(self, cases, strict=True)

    def test_text_depth(self):
        cases = []
        for head in DEPTH_HEADS:
            cases.extend([
                case("VARIABLE Factor -" + FRACTION, head + " -Factor", "semantic.text_depth.range", "-Factor"),
                case("VARIABLE Factor " + FRACTION + "\nVARIABLE Other Factor",
                     head + " +Other", "semantic.text_depth.range", "+Other"),
                case("VARIABLE Factor " + FRACTION, head + " Factor + 1"),
            ])
        check_matrix(self, cases, strict=True)
