"""Polygon counts use the same ordered integer bounds as other count operations."""

from tests.parser_checks import CrossParserChecks, check_matrix


class BooleanIntervalTests(CrossParserChecks):
    def test_count_endpoints(self):
        prefix = "LAYER M 1\nVARIABLE Cutoff 4\nVARIABLE Limit ENVIRONMENT\nX = "
        rows = [(prefix + expr, []) for expr in (
            "M AND >= 4 <= 4", "AND M < 5 >= Cutoff", "AND M < 5 >= Limit",
            "AND M > 9007199254740992 <= 9007199254740993",
            "AND M < 90071992547409930e-1 >= 9007199254740992",
        )]
        for expr, second in (
            ("AND M >= 5 < 3", "< 3"),
            ("M AND <= 3 > 3", "> 3"),
            ("AND M >= Cutoff < 4", "< 4"),
            ("AND M < 4 >= (2 + 2)", ">= (2 + 2)"),
            ("AND M >= 9007199254740993 <= 9007199254740992", "<= 9007199254740992"),
        ):
            src = prefix + expr
            rows.append((src, [("semantic.boolean.interval", "error", src.rindex(second), len(src))]))
        check_matrix(self, rows, strict=True)

    def test_invalid_endpoint_does_not_imply_empty_interval(self):
        self.check("LAYER M 1\nX = AND M > 2.5 <= 1", "semantic.boolean.count", "2.5")
