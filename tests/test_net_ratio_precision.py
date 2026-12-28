"""Exact report counts and boundaries of the MAXIMUM scalar."""

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks, check_matrix


PRE = "LAYER A 1\nLAYER B 2\nVARIABLE K ENVIRONMENT\n"
ROW = "Out = NET AREA RATIO A B > 1 RDB o A MAXIMUM"
MAXIMUM = "semantic.ratio.maximum"
RANGE = "semantic.directive.invalid_value"


class NetRatioPrecisionTests(CrossParserChecks):
    def test_report_counts(self):
        cases = []

        def add(field, code, prefix=PRE + ROW + " ", suffix="\nPRECISION 400"):
            want = [(code, "error", len(prefix), len(prefix + field))] if code else []
            cases.append((prefix + field + suffix, want))

        for code, fields in (
            (None, ("0", "-0.0", "0e-9999", "9007199254740993", "90071992547409930e-1",
                    "1e300", "(+ /* 1.5 */ 3.00)", "K", "(K + 1)",
                    "(3.5 - 0.5)", "FLOOR(2.5)")),
            (MAXIMUM, ("-1", "2.5", "(5 / 2)", "0.99999999999999999", "(1.0000000000000001)",
                       "9007199254740992.5", "90071992547409931e-1", "- /* 3 */ -1.0000000000000001")),
            (RANGE, ("1e309", "-1e-400", "+ /* 1 */ (1e400)", "(1e200 * 1e200)")),
            ("semantic.numeric.domain", ("(1 / 0)",)),
        ):
            for field in fields:
                add(field, code)
        for number, code in (("20e-1", None), ("2.0000000000000001", MAXIMUM)):
            add("+ // 1.5\r\n " + number, code)
            add("+}\n# 7.5\ntvf::VERBATIM {" + number, code,
                "#!tvf\ntvf::VERBATIM {" + PRE + ROW + " ", "}")
        for strict in (True, False):
            check_matrix(self, cases, strict=strict)

    def test_only_maximum_is_an_integer(self):
        row = ("Out = NET AREA RATIO A SCALE BY 1.25 OVER B > 0.25 "
               "RDB ONLY o MAG 1.5 BY LAYER A MAXIMUM 2 B MAXIMUM + /* 4 */ 1.0000000000000001")
        tail = "DRC NAR RDB DETAILED YES"
        src = PRE + row + " " + tail
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements[-2:]], [row, tail])
        self.check(src, MAXIMUM, "+ /* 4 */ 1.0000000000000001")

    def test_missing_maximum_preserves_next_statement(self):
        strict, recovered = [], []
        for sign, gap, tail in (
            ("", " ", "PRECISION 400"),
            (" +", " /* 4 */ ", "DRC NAR RDB DETAILED YES"),
            (" -", " ", "Next = COPY A"),
            (" +", " // 4\r\n", "LAYER Z 3"),
            ("", "\n", "A AND B"),
            (" -", "\n", "1 AND 2"),
        ):
            row = ROW + sign
            start = len(PRE + row + gap)
            end = start + len(tail.split()[0])
            src = PRE + row + gap + tail
            error, kept = parse(src).statements[-2:]
            self.assertIsInstance(error, ast.ErrorNode)
            self.assertEqual((error.source_text, kept.source_text), (row, tail))
            strict.append((src, [("validation.parse_error", "error", start, end)]))
            recovered.append((src, [("parser.parse_error", "warning", start, end),
                                    ("semantic.error_node", "error", len(PRE), len(PRE + row))]))
        check_matrix(self, strict, strict=True)
        check_matrix(self, recovered)
