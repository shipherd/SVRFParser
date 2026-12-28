"""Preserve which side of one an input was on before binary64 rounding."""

from tests.parser_checks import CrossParserChecks, check_matrix


BELOW = "0.99999999999999999999"
ABOVE = "1.00000000000000000001"
INVALID = "semantic.directive.invalid_value"
DIMENSION = "semantic.analyze.dimension"


class UnitBoundaryValues(CrossParserChecks):
    def test_direct_and_aliased_fractions(self):
        cases = []
        for value, side in ((BELOW, -1), ("999999999999999999e-18", -1),
                            ("1.0000", 0), ("100e-2", 0), (ABOVE, 1), ("100000000000000001e-17", 1)):
            for setup, ref in (("", value), (f"VARIABLE FactQ {value}\nVARIABLE AliasQ FactQ\n", "AliasQ")):
                for prefix, bad, code in (
                    ("PEX DENSITY LayerQ ESTIMATE ", side > 0, INVALID),
                    ("PEX DENSITY LayerQ CONTEXT ", side > 0, INVALID),
                    ("PEX DENSITY LayerQ WINDOW 8 4 ", side > 0, INVALID),
                    ("OutQ = DFM ANALYZE LayerQ WINDOW ", side < 0, DIMENSION),
                    ("OutQ = DFM ANALYZE LayerQ NUMWIN 2 OVERLAP ", side >= 0, DIMENSION),
                    ("RESOLUTION ", side != 0, INVALID),
                ):
                    src = "LAYER LayerQ 1\n" + setup + prefix + ref
                    cases.append((src, [(code, "error", len(src)-len(ref), len(src))] if bad else []))
        check_matrix(self, cases, strict=True)

    def test_all_covering_branches_must_violate_the_bound(self):
        for left, right in ((ABOVE, BELOW), (BELOW, ABOVE), (ABOVE, "1"), ("1", ABOVE), (BELOW, "1"),
                            ("1", BELOW), (ABOVE, ABOVE), (BELOW, BELOW)):
            src = (f"LAYER LayerQ 1\n#IFDEF FlagQ\nVARIABLE RateQ {left}\n#ELSE\n"
                   f"VARIABLE RateQ {right}\n#ENDIF\nVARIABLE AliasQ RateQ\n")
            values = {left, right}
            for row, invalid, code in (
                ("PEX DENSITY LayerQ ESTIMATE AliasQ", values == {ABOVE}, INVALID),
                ("OutQ = DFM ANALYZE LayerQ WINDOW AliasQ", values == {BELOW}, DIMENSION),
                ("OutQ = DFM ANALYZE LayerQ NUMWIN 2 OVERLAP AliasQ", BELOW not in values, DIMENSION),
                ("RESOLUTION AliasQ", "1" not in values, INVALID),
                ("PRECISION AliasQ", False, INVALID),
                ("PRECISION AliasQ 2", "1" not in values, INVALID),
            ):
                with self.subTest(left=left, right=right, row=row):
                    site = row if row.startswith("PRECISION") else "AliasQ"
                    self.check(src + row, code if invalid else None, site)

    def test_outside_literal_and_roundtrip(self):
        for value in (BELOW, "1", ABOVE):
            row = "PEX DENSITY OUTSIDE " + value
            self.trees(row)
            self.check(row, INVALID if value == ABOVE else None, value)
