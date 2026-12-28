"""Exact integer operands for result limits and inherited check-map counts."""

import unittest

from tests.parser_checks import check_matrix


BAD = "semantic.directive.invalid_value"
FRACTION = "7.00000000000000001"
DECL = f"VARIABLE Quota {FRACTION}\n"


def case(prefix, field, code=None, tail=""):
    want = [(code, "error", len(prefix), len(prefix) + len(field))] if code else []
    return prefix + field + tail, want


class ResultLimitIntegerFields(unittest.TestCase):
    def test_count_operands(self):
        cases = []
        for minimum, heads in (
            (0, ("DRC MAXIMUM RESULTS", "DRC MAXIMUM RESULTS NAR", "ERC MAXIMUM RESULTS")),
            (4, ("DRC MAXIMUM VERTEX", "ERC MAXIMUM VERTEX")),
            (1, ("LVS PATHCHK MAXIMUM RESULTS", "LVS REPORT MAXIMUM", "PERC REPORT MAXIMUM",
                 "PERC REPORT PLACEMENT LIST MAXIMUM", "VIRTUAL CONNECT REPORT MAXIMUM")),
        ):
            for head in heads:
                prefix = head + " "
                cases.extend([
                    case(prefix, FRACTION, BAD),
                    case(DECL + prefix, "Quota", BAD),
                    case(prefix, f"{minimum}.0"),
                    case(prefix, str(minimum - 1), BAD),
                    case(prefix, "7.5", BAD),
                    case(DECL + prefix, "Quota + 1"),
                ])
        check_matrix(self, cases, strict=True)

    def test_finite_expressions(self):
        prefix = "DRC MAXIMUM RESULTS "
        cases = [case(prefix, field, BAD) for field in (
            "1e500", "1e-500", "(1e308 * 10)", "1e-300 * 1e-300", "7 / 2")]
        cases.extend([case(prefix, "0e-500"), case(prefix, "3.5 * 2"),
                      case(prefix, "7 / 0", "semantic.numeric.domain")])
        check_matrix(self, cases, strict=True)

    def test_inherited_map_limits(self):
        cases = []
        for head, option, conflict in (
            ("DRC MAXIMUM RESULTS ESTIMATE ", "MAXIMUM RESULTS", "semantic.check_map.maximum_results"),
            ("DRC MAXIMUM VERTEX ", "MAXIMUM VERTICES", "semantic.check_map.maximum_vertices"),
        ):
            maps = "\nDRC CHECK MAP R First\nDRC CHECK MAP R Second "
            cap = option + " 8"
            cases.extend([
                case(head, FRACTION, BAD, maps + cap),
                case(DECL + "VARIABLE CapN -Quota\n" + head, "-CapN", BAD, maps + cap),
                case("VARIABLE Quota ENVIRONMENT\n" + head, "Quota", tail=maps + cap),
                case(head, "Missing", "semantic.reference.scalar_undefined", maps + cap),
                case("VARIABLE Quota 7.0\n" + head + "Quota" + maps, cap, conflict),
            ])
        check_matrix(self, cases, strict=True)
