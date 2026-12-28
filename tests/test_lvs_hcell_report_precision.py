"""Exact expansion counts and statement boundaries after a grouped count."""

from svrf_parser import parse
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix


PREFIX = "LVS HCELL REPORT Out BY HCELL WITH EXPANDED "
INVALID = "semantic.directive.invalid_value"


class LvsHcellReportPrecisionTests(CrossParserChecks):
    def test_counts(self):
        cases = []
        for field in ("1", "+ /* sign */\n 1.0", "(+ // sign\r\n .1200e2)", "9007199254740993",
                      "90071992547409930e-1", "1e308"):
            cases.append((PREFIX + field + " LAYER Kept 9", []))
        for field in ("0.99999999999999999", "1.0000000000000001", "9007199254740992.5",
                      "+ /* sign */\n 90071992547409931e-1", "(1.00000000000000001)",
                      "(+ // sign\r\n 10.000000000000001e-1 /* end */)", "(- /* sign */ 2)",
                      "0", "1e-999", "(+ /* sign */ 1e309)", "9" * 309):
            row = PREFIX + field
            cases.append((row + "\nLAYER Kept 9", [(INVALID, "error", len(PREFIX), len(row))]))
        check_matrix(self, cases, strict=True)

    def test_grouped_spelling_survives_formatting(self):
        digits = "1.0000000000000001"
        field = "(+ /* sign */\n " + digits + " /* end */)"
        tree = parse(PREFIX + field, strict=True)
        count, = tree.statements[0].arguments[-1].arguments
        self.assertEqual(count.source_text, field)
        self.assertIn(digits, SvrfPrinter().emit(tree))

    def test_grouped_count_before_statement(self):
        cases = []
        for following in ("BY = COPY 1", "WITH = COPY 2", "COPY 3", "AREA 1 > 2", "AND 1 2", "WITH WIDTH 1 < 3"):
            row = PREFIX + "(+ /* sign */ 1.0000000000000001)"
            cases.append((row + " " + following, [(INVALID, "error", len(PREFIX), len(row))]))
        check_matrix(self, cases, strict=True)

    def test_recovery(self):
        strict, recovered = [], []
        for field, gap, site in (("(+ 2) BY HCELL", "\n", "BY"), ("(3) WITH EXPANDED 2", " ", "WITH"),
                                 ("+", " /* sign */\n", "+"), ("(-", "", "-"), ("(+ /* sign */ 4", "\n", "LVS"),
                                 ("", " (1) WITH WIDTH < 3\n", "("), ("", " (1 AND 2) AND 3\n", "(")):
            row = (PREFIX + field).rstrip()
            src = row + gap + "LVS HCELL REPORT Kept WITH EXPANDED 0"
            pos = src.index(site, len(PREFIX))
            strict.append((src, [("validation.parse_error", "error", pos, pos + len(site))]))
            recovered.append((src, [("parser.parse_error", "warning", pos, pos + len(site)),
                                    (INVALID, "error", len(src) - 1, len(src)),
                                    ("semantic.error_node", "error", 0, len(row))]))
        check_matrix(self, strict, strict=True)
        check_matrix(self, recovered)
