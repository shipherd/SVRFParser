"""Literal precision and recovery for the two LVS short-control limits."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_lvs_short_controls import SEEDS, SHORTS


INVALID = "semantic.directive.invalid_value"


class LvsShortControlsPrecisionTests(CrossParserChecks):
    def test_positive_integer_literals(self):
        valid = ("1", "9007199254740993", "1e308", "100.00e-2", "+ /* 0.5 */\n 1.20e+1")
        invalid = ("0", "- /* 1 */\n 2", "0.99999999999999999", "9007199254740992.5",
                   "+ // 7\r\n 1.0000000000000001", "100000000000000001e-17",
                   "1e309", "9" * 310, "+ /* 1 */ 1e-500", "-\n1e309")
        cases = [(SHORTS + " ALL " + SEEDS + " 1", [])]
        for head, following in ((SHORTS, SEEDS), (SEEDS, SHORTS)):
            start = len(head) + 1
            for field in valid + invalid:
                src = f"{head} {field} {following} 1"
                want = [] if field in valid else [(INVALID, "error", start, start + len(field))]
                cases.append((src, want))
        check_matrix(self, cases, strict=True)

    def test_split_sign_recovery(self):
        cases = []
        for head, following in ((SHORTS, SEEDS), (SEEDS, SHORTS)):
            for field, gap in (("+", " // next\n"), ("+ // split\r\n ALL", " "),
                               ("-\n 3::", " "), ("1 +\n 2", " ")):
                bad = f"{head} {field}"
                src = f"{bad}{gap}{following} 0"
                sign = bad.index("-" if field.startswith("-") else "+")
                cases.append((src, [
                    ("parser.parse_error", "warning", sign, sign + 1),
                    (INVALID, "error", len(src) - 1, len(src)),
                    ("semantic.error_node", "error", 0, len(bad)),
                ]))
        check_matrix(self, cases)
