"""Integer restrictions apply to each complete DFM ASSERT NUMBER operand."""

from tests.parser_checks import CrossParserChecks, check_matrix


HEAD = "DFM ASSERT NUMBER [INTEGER] "
NUMBER = "semantic.dfm_assert.number"
RANGE = "semantic.directive.invalid_value"


def error(src, field, code=NUMBER):
    start = src.rindex(field)
    return code, "error", start, start + len(field)


class DfmAssertPrecision(CrossParserChecks):
    def test_literal_precision_and_range(self):
        cases = [(HEAD + field, []) for field in (
            "0e-500", "9007199254740993", "90071992547409930e-1", "1e300",
            "+ /* 4.5 */ 1.2000E+1", "- // 1.5\r\n (20.00e-1)",
        )]
        for field in ("0.99999999999999999", "9007199254740992.5", "90071992547409931e-1",
                      "((1.00000000000000001))", "- /* 4 */ 1.00000000000000001",
                      "+ // 4\r\n (1.00000000000000001)", "- // 7\n 1.20000000000000001E+1"):
            cases.append((HEAD + field, [error(HEAD + field, field)]))
        for field in ("1e400", "- // 3\n 1e-400", "(1e308 * 10)", "EXP(1000)"):
            cases.append((HEAD + field, [error(HEAD + field, field, RANGE)]))
        split = "+}\n# 3\ntvf::VERBATIM {1.00000000000000001"
        src = "#!tvf\ntvf::VERBATIM {" + HEAD + split + "}"
        cases.append((src, [error(src, split)]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_operand_roles_and_single_diagnostics(self):
        bad = "-1.00000000000000001"
        combined = "DFM ASSERT NUMBER [INTEGER POSITIVE GRID] " + bad + " 0.5 1e400"
        folded = "VARIABLE ratioA .5\n" + HEAD + "ratioA (1 / 2) (1.5 * 2) FLOOR(2.5) (2 / 0)"
        split = "1 * - // sign\n (.5)"
        missing = HEAD + "missingA"
        guarded = "#DEFINE enabledA\n#IFNDEF enabledA\n" + HEAD + "1e400\n#ELSE\n" + HEAD + bad + "\n#ENDIF"
        check_matrix(self, [
            (combined, sorted([error(combined, bad), error(combined, "0.5"), error(combined, "1e400", RANGE)])),
            (folded, [error(folded, "ratioA"), error(folded, "(1 / 2)"),
                      error(folded, "(2 / 0)", "semantic.numeric.domain")]),
            (HEAD + split, [error(HEAD + split, split)]),
            (missing, [error(missing, "missingA", "semantic.reference.scalar_undefined")]),
            ("DMACRO checkA argA { " + HEAD + "argA (argA + 1) }", []),
            (guarded, [error(guarded, bad)]),
            ("DFM ASSERT NUMBER " + bad + "\nDFM ASSERT NUMBER [POSITIVE] .5 1.00000000000000001", []),
        ], strict=True)

    def test_required_number_before_prefix_operation(self):
        prefix = "LAYER aa 1\nLAYER bb 2\n"
        cases = []
        for field in ("1.00000000000000001", "- // sign\r\n 9007199254740992.5", "(1 / 2)", "1 + .5"):
            src = prefix + HEAD + field + " AND aa bb\n" + HEAD + "2 1 AND bb"
            cases.append((src, [error(src, field)]))
        check_matrix(self, cases, strict=True)

    def test_recovery_before_next_assertion(self):
        cases = []
        for field, site in (("+", "+"), ("- // sign\n (1 + )", ")")):
            bad = HEAD + field
            for gap in (" ", " // next\r\n"):
                fraction = "1.00000000000000001"
                src = bad + gap + HEAD + fraction
                at = bad.rindex(site)
                cases.append((src, [
                    ("parser.parse_error", "warning", at, at + len(site)),
                    error(src, fraction),
                    ("semantic.error_node", "error", 0, len(bad)),
                ]))
        check_matrix(self, cases)
