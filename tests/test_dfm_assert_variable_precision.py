"""Variable precision in DFM ASSERT integer restrictions and ANALYZE counts."""

from tests.parser_checks import CrossParserChecks, check_matrix


_ROUNDED = "VARIABLE Quota 1.00000000000000001\n"
_ANALYZE = "LAYER W 1\nGrid = DFM ANALYZE W "


class DfmVariablePrecision(CrossParserChecks):
    def test_integer_operands(self):
        cases = []
        for head, code in (
            ("DFM ASSERT NUMBER [INTEGER] ", "semantic.dfm_assert.number"),
            (_ANALYZE + "NUMWIN ", "semantic.analyze.dimension"),
        ):
            for prefix, field in (
                (_ROUNDED + head, "Quota"),
                (_ROUNDED + "VARIABLE AliasN Quota\n" + head, "AliasN"),
                (_ROUNDED + head, "-(-Quota)"),
                (_ROUNDED + head + "2 ", "(+Quota)"),
            ):
                src = prefix + field
                cases.append((src, [(code, "error", len(prefix), len(src))]))
            cases.extend([
                ("VARIABLE Quota 2.0\n" + head + "Quota", []),
                (_ROUNDED + head + "(Quota + 1)", []),
                ("VARIABLE Quota ENVIRONMENT\n" + head + "Quota", []),
                ("#IFDEF Flag\n" + _ROUNDED + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n" + head + "Quota", []),
            ])
        cases.extend([
            (_ROUNDED + "DFM ASSERT NUMBER [POSITIVE] Quota", []),
            (_ROUNDED + _ANALYZE + "WINDOW Quota", []),
        ])
        check_matrix(self, cases, strict=True)
