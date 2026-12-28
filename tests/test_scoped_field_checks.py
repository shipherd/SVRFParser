"""Check prior variable facts and dimension boundaries in both parsers."""

from tests.parser_checks import CrossParserChecks, check_matrix


class ScopedFieldChecks(CrossParserChecks):
    def test_only_definite_values_are_checked(self):
        cases = []
        for row, code in (
            ("PEX NETLIST OutQ DSPF MultQ LAYOUTNAMES", "semantic.directive.invalid_value"),
            ("RuleQ { DENSITY 1 > 0 WINDOW 14 STEP 2 MultQ }", "semantic.density.dimension"),
            ("LAYOUT WINDOW CELL TileQ HALO MultQ", "semantic.window_cell.distance"),
        ):
            for setup, bad in (
                ("VARIABLE MultQ 1\n", False),
                ("VARIABLE MultQ -1\n", True),
                ("VARIABLE BaseQ 0\nVARIABLE MultQ BaseQ\n", True),
                ("#IFDEF TestQ\nVARIABLE MultQ 0\n#ELSE\nVARIABLE MultQ 0\n#ENDIF\n", True),
                ("#IFDEF TestQ\nVARIABLE MultQ 0\n#ELSE\nVARIABLE MultQ 1\n#ENDIF\n", False),
            ):
                src = setup + row
                pos = src.rindex("MultQ")
                cases.append((src, [(code, "error", pos, pos+5)] if bad else []))
        check_matrix(self, cases, strict=True)

    def test_density_step_axes(self):
        self.check("VARIABLE SpanQ 14\nVARIABLE PitchQ 4\n"
                   "Q { DENSITY 1 > .5 WINDOW 8 SpanQ STEP 2 PitchQ }", "semantic.density.step", "PitchQ")
        self.check("VARIABLE SpanQ 14\nQ { DENSITY 1 > .5 WINDOW 8 SpanQ STEP 2 7 }")

    def test_halo_type(self):
        self.check('VARIABLE GapQ "wide"\nLAYOUT WINDOW CELL BlockQ HALO GapQ',
                   "semantic.window_cell.distance", "GapQ")

    def test_optimizer_dimensions(self):
        base = 'DFM SPEC OPTIMIZE DATA "Trial" [AREA(_FILL_)/AREA()] < 0.5 '
        for body, bad in (("WINDOW STEP 2", "WINDOW"), ("WINDOW 4 STEP", "STEP"),
                          ("WINDOW 8 4 3", "3"), ("WINDOW 8 STEP 2 4 5", "5")):
            self.check(base + body, "semantic.directive.argument_shape", bad)
        for body in ("WINDOW 4 STEP 2", "WINDOW 8 6 STEP 4 3 BACKUP SMOOTH < 1"):
            self.check(base + body)
            self.trees(base + body)
