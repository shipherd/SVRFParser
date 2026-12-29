"""Diagnostic order and spans for branch-sensitive DFM specifications."""

from tests.parser_checks import CrossParserChecks


SHAPE = 'DFM SPEC FILL SHAPE "TileQ" '


class DfmClauseValidationTests(CrossParserChecks):
    def check_order(self, src, *issues):
        expected = []
        for code, site in issues:
            start = src.index(site)
            expected.append((code, "error", start, start + len(site)))
        for strict in (False, True):
            with self.subTest(strict=strict):
                self.check_diagnostics(src, expected, strict, ordered=True)

    def test_shape_reports_arguments_before_primitive_count(self):
        src = (SHAPE + "ExtraQ\n#IFDEF SwitchQ\nRECTFILL 1\n"
               "#ELSE\nPOLYFILL 1\nSTRIPE 1\n#ENDIF")
        self.check_order(src,
                         ("semantic.dfm.unexpected_shape_argument", "ExtraQ"),
                         ("semantic.dfm.shape_arguments", "RECTFILL 1"),
                         ("semantic.dfm.shape_arguments", "POLYFILL 1"),
                         ("semantic.dfm.shape_primitive", src))

    def test_shape_counts_each_path(self):
        branches = ("#IFDEF A_Q\nRECTFILL 0 0 1 1\n#ELSE\n#IFDEF B_Q\nSTRIPE 1\n"
                    "#ELSE\nARRAYFILL 0 0 2 2 ASTEP 3 NCOL 2 NROW 4\n#ENDIF\n#ENDIF")
        self.check(SHAPE.rstrip() + "\n" + branches)
        for body in ("#IFDEF A_Q\nSTRIPE 1\n#ENDIF",
                     "RECTFILL 0 0 1 1\n#IFDEF A_Q\nSTRIPE 1\n#ENDIF"):
            src = SHAPE.rstrip() + "\n" + body
            self.check(src, "semantic.dfm.shape_primitive", src)

    def test_shape_argument_sites(self):
        for clause in ("POLYFILL 0 0 1 0 1 1 2", "STRETCHFILL 0 0 1 1 3 0 1 2",
                       "ARRAYFILL 0 0 2 2 ASTEP 3 NROW 2 NCOL 4"):
            with self.subTest(clause=clause):
                self.check(SHAPE + clause, "semantic.dfm.shape_arguments", clause)
        self.check(SHAPE + "RECTFILL 0 0 1 1 9", "semantic.dfm.shape_arguments", "9")

    def test_optimizer_reports_fields_before_branch_mismatch(self):
        spec = ('DFM SPEC OPTIMIZE "PlanQ" BALANCE GUARDED GuardQ\n'
                '#IFDEF SwitchQ\nOPTIMIZABLE MetalQ\nOPTIMIZER "LocalQ"\n'
                '#ELSE\nOPTIMIZABLE GuardQ MetalQ\n#ENDIF')
        self.check_order("LAYER GuardQ 1\nLAYER MetalQ 2\n" + spec,
                         ("semantic.dfm_optimize.layers", "OPTIMIZABLE MetalQ"),
                         ("semantic.dfm_optimize.optimizer", 'OPTIMIZER "LocalQ"'),
                         ("semantic.dfm_optimize.clause_order", spec))

    def test_optimizer_data_reports_each_extra_axis(self):
        src = ('DFM SPEC OPTIMIZE DATA "TrialQ" [AREA(_FILL_)/AREA()] < 0.5 '
               'WINDOW 8 4 13 STEP 2 3 17')
        self.check_order(src, ("semantic.directive.argument_shape", "13"),
                         ("semantic.directive.argument_shape", "17"))
