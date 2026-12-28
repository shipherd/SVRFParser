"""Exact literal and field boundaries for hierarchy depths."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_text_controls import DEPTH_HEADS


RANGE = "semantic.text_depth.range"
FRACTION = "1.00000000000000001"


def depth_case(head, field, code=None, *, prefix="", tail="\nPORT LAYER TEXT 7"):
    before = prefix + head + " "
    src = before + field + tail
    return src, [(code, "error", len(before), len(before) + len(field))] if code else []


class TextControlsPrecision(CrossParserChecks):
    def test_exact_depth_literals(self):
        bad = (FRACTION, "0.99999999999999999", "100000000000000001e-17", "9007199254740992.5",
               "1e-400", "1e310", "9" * 5000, "(" + FRACTION + ")", "(+ /* sign */\n" + FRACTION + ")",
               "+\n(" + FRACTION + ")", "-\n(1e310)", "+\n1e310", "-\n1e-400", "(- -1e-400)", "-\n1")
        good = ("PRIMARY", "ALL", "0", "-0e-500", "1.0", "10e-1", "9007199254740993",
                "+ // sign\n(2.0)", "(- -2)", "(0.5 * 4)")
        cases = []
        for head in DEPTH_HEADS:
            cases.extend(depth_case(head, field, RANGE) for field in bad)
            cases.extend(depth_case(head, field) for field in good)
        check_matrix(self, cases, strict=True)

    def test_scalar_depths(self):
        prefix = "VARIABLE StepN 0.5\nVARIABLE RuntimeN ENVIRONMENT\n"
        fields = (("RuntimeN", None), ("(RuntimeN + 0.5)", None), ("StepN * 2", None),
                  ("StepN", RANGE), ("(1 - 2)", RANGE), ("(3 / 2)", RANGE),
                  ("(1 / 0)", "semantic.numeric.domain"))
        check_matrix(self, [depth_case(head, field, code, prefix=prefix)
                            for head in DEPTH_HEADS for field, code in fields], strict=True)

    def test_group_before_independent_operation(self):
        cases = []
        for head in DEPTH_HEADS:
            for tail in (" AND 1 2", " (1) AND 2", " 1 SIZE BY 0.5", "\n1 AREA > " + FRACTION):
                cases.append(depth_case(head, "(2)", tail=tail))
                cases.append(depth_case(head, "+\n(" + FRACTION + ")", RANGE, tail=tail))
        check_matrix(self, cases, strict=True)

    def test_malformed_depth_preserves_next_directive(self):
        cases = []
        for head in DEPTH_HEADS:
            for field, site in (("()", ")"), ("+\n(1 + )", ")"), ("+\n(", "+"),
                                ("$", "$"), ("1 + $", "1"), ("ALL 2", "2")):
                broken = head + " " + field
                pos = broken.rindex(site)
                for gap in (" ", "\n"):
                    src = broken + gap + "PRECISION 0"
                    cases.append((src, [
                        ("parser.parse_error", "warning", pos, pos + 1),
                        ("semantic.directive.invalid_value", "error", len(broken + gap), len(src)),
                        ("semantic.error_node", "error", 0, len(broken)),
                    ]))
        check_matrix(self, cases)
