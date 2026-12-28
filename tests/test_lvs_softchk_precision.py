"""Exact SOFTCHK layer IDs and inclusive result counts."""

from tests.parser_checks import CrossParserChecks, check_matrix


CHECK = "LVS SOFTCHK "
LIMIT = CHECK + "MAXIMUM RESULTS "
LAYER_ERROR = "semantic.lvs_softchk.layer_number"
COUNT_ERROR = "semantic.directive.invalid_value"
MAXIMUM = 2**64


def case(prefix, field, code=None, tail=""):
    start = len(prefix)
    want = [(code, "error", start, start + len(field))] if code else []
    return prefix + field + tail, want


class LvsSoftchkPrecisionTests(CrossParserChecks):
    def test_layer_numbers_and_lower_lookup(self):
        connected = "CONNECT 11\nSCONNECT 11 0 12 1048575 BY 5\n"
        tail = " UPPER ALL " + LIMIT + "ALL"
        cases = [case(connected + CHECK, field, tail=tail) for field in (
            "- /* 4 */ 0e-500", "+ // split\r\n 120e-1", "10485750e-1")]
        for field in ("+ /* 12 */ 12.0000000000000001", "11.9999999999999999",
                      "1048575.00000000001", "1e-500", "- // split\n 1e-500", "1e500"):
            # Neither a rounded match nor a missing lower should hide or add an error.
            for base in ("", connected):
                cases.append(case(base + CHECK, field, LAYER_ERROR, tail))
        cases.append(case(CHECK, "12.0", "semantic.lvs_softchk.not_lower", tail))
        check_matrix(self, cases, strict=True)

    def test_count_boundaries(self):
        valid = ("1.0", "-(-1)", "-(-0.1e1)", str(MAXIMUM - 1), str(MAXIMUM), f"-(- /* 8 */ {MAXIMUM})",
                 "1844674407370955161e1", "1.8446744073709551616e+19",
                 f"(+ // split\r\n 00{MAXIMUM}00e-2 /* 0 */)")
        invalid = ("- // split\n 1.0", "0.999999999999999999", "1.00000000000000001", "-(-1.00000000000000001)",
                   str(MAXIMUM + 1), f"-(-{MAXIMUM + 1})", f"({MAXIMUM - 1}.5 /* 1 */)",
                   f"+ // split\n {MAXIMUM + 1}.0", "1844674407370955162e1",
                   "(+ /* 5 */ 1.8446744073709551617e19)", "1e-500", "-(-1e500)")
        tail = " LVS ABORT ON SOFTCHK YES"
        cases = [case(LIMIT, field, tail=tail) for field in valid]
        cases.extend(case(LIMIT, field, COUNT_ERROR, tail) for field in invalid)
        check_matrix(self, cases, strict=True)

    def test_scalar_results(self):
        cases = [case(LIMIT, field) for field in ("2 ^ 64", "1.5 * 2", "($CapN + 1)", "ALL")]
        cases.extend(case(LIMIT, field, COUNT_ERROR) for field in (
            "2 ^ 65", "5 / 2", "1e500 + 1", "1 + 1e-500", "(1e308 * 10)", "1e-300 * 1e-300"))
        cases.append(case(LIMIT, "7 / 0", "semantic.numeric.domain"))
        cases.append(case(LIMIT, "CapN", "semantic.reference.scalar_undefined"))
        cases.append(case("VARIABLE CapN 0\n" + LIMIT, "CapN", COUNT_ERROR))
        check_matrix(self, cases, strict=True)

    def test_recovery_after_split_sign(self):
        cases = []
        for head, following, field, code in ((CHECK, LIMIT, "0", COUNT_ERROR),
                                             (LIMIT, CHECK, "-1", LAYER_ERROR)):
            for sign in ("+", "-"):
                bad = head + sign
                src, want = case(bad + " // split\r\n" + following, field, code)
                want.extend([("parser.parse_error", "warning", len(head), len(bad)),
                             ("semantic.error_node", "error", 0, len(bad))])
                cases.append((src, sorted(want)))
        check_matrix(self, cases)
