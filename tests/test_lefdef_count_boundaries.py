"""Check warning counts that binary floating point cannot distinguish."""

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "DFM LEFDEF WARNING LIMIT "
INVALID = "semantic.directive.invalid_value"


class LefdefCountBoundaries(CrossParserChecks):
    def test_exact_counts(self):
        valid = (
            "1.0000000000000000000", "9007199254740993", "9007199254740993.0",
            "90071992547409930e-1", "1.2000E+1", ".001000e3", "1e300",
            "+ /* 3.5 */ 120.00E-1", "10e-" + "0" * 40 + "1",
        )
        invalid = (
            "1.0000000000000000001", "0.9999999999999999999", "9007199254740992.5",
            "90071992547409931e-1", "1.2000000000000000001E+1", ".0010000000000000001e3",
            "+ /* 3 */ 120.00000000000000001E-1", "1e309", "1e-400",
        )
        cases = [(HEAD + field, []) for field in valid]
        cases.extend((HEAD + field, [(INVALID, "error", len(HEAD), len(HEAD + field))])
                     for field in invalid)
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_split_sign(self):
        for number, code in (("2.0000000000000000001", INVALID), ("2.0", None)):
            with self.subTest(number=number):
                field = "+}\n# 7.5\ntvf::VERBATIM {" + number
                src = "#!tvf\ntvf::VERBATIM {" + HEAD + field + "}"
                self.check(src, code, field)

    def test_adjacent_counts(self):
        field = "+ // 4\r\n 2.0000000000000000001"
        for gap in (" ", "\n"):
            with self.subTest(gap=gap):
                rows = [HEAD + field, HEAD + "20e-1", HEAD + "3.5"]
                src = gap.join(rows)
                tree, _ = self.trees(src)
                self.assertEqual([node.source_text for node in tree.statements], rows)
                for strict in (False, True):
                    self.check_diagnostics(src, [
                        (INVALID, "error", len(HEAD), len(rows[0])),
                        (INVALID, "error", src.index("3.5"), len(src)),
                    ], strict)
