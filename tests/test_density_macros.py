"""Density option grammar and invocation-time constraints."""

from itertools import product

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix


BASE = "LAYER Metal 1\nLAYER RegionId 2\n#USING KEYWORD FMACRO\n"
WINDOW = "DMACRO WindowOf WidthId { WINDOW WidthId INSIDE OF LAYER RegionId }\n"
OP = "DENSITY Metal > 0 "
BAD_STEP = "semantic.density.step"
DEPENDENCY = "semantic.density.option_dependency"


class DensityMacros(CrossParserChecks):
    def test_option_fragment_and_report_belong_to_their_parent(self):
        for call in ("FMACRO WindowOf(12)", "CMACRO WindowOf 12", "\n CMACRO WindowOf\n 12\n"):
            src = BASE + WINDOW + "CheckA { " + OP + call + ' STEP 4 RDB "Mixed.Db"\n COPY Metal }'
            tree, _ = self.trees(src)
            fragment, = tree.statements[3].body
            self.assertIsInstance(fragment, ast.DensityOptions)
            self.assertEqual([m.kind for m in fragment.modifiers], ["WINDOW", "INSIDE OF LAYER"])
            self.assertEqual(fragment.modifiers[1].arguments[0].source_text, "RegionId")
            density, other = tree.statements[-1].body
            self.assertEqual([type(m) for m in density.modifiers],
                             [ast.MacroCall, ast.DensityDimensions, ast.DensityReport])
            self.assertEqual(density.modifiers[-1].destination, "Mixed.Db")
            self.assertEqual(other.op, "COPY")
            self.check(src)

    def test_fragment_fields_compose_with_direct_and_forwarded_fields(self):
        for tail, code, site in (("CMACRO WindowOf 12 STEP 4", None, ""),
                                 ("CMACRO WindowOf 10 STEP 4", BAD_STEP, "4"),
                                 ("CMACRO WindowOf (4-4) STEP 4", "semantic.density.dimension", "(4-4)"),
                                 ("CMACRO WindowOf 12 STEP 16", BAD_STEP, "16")):
            self.check(BASE+WINDOW+OP+tail, code, site)
        pre = BASE + "DMACRO StepOf P { STEP (P * 2) }\nDMACRO Relay X { CMACRO StepOf (X+1) }\n"
        self.check(pre+OP+"WINDOW 24 FMACRO Relay(3)")
        self.check(pre+OP+"WINDOW 24 FMACRO Relay((6/2+1))", BAD_STEP, "(6/2+1)")
        self.check(pre+OP+"CMACRO Relay 1", "semantic.density.window", "CMACRO Relay 1")
        self.check(BASE+OP+"CMACRO WindowOf 12 STEP 4\n"+WINDOW)

    def test_complete_operation_macro_and_next_definition_remain_separate(self):
        pre = BASE+"DMACRO OtherCheck { COPY Metal }\n"+WINDOW
        for gap in (" ", "\n "):
            src = pre+"CheckA { "+OP+"WINDOW 12"+gap+"CMACRO OtherCheck\nCOPY Metal }"
            tree, _ = self.trees(src)
            body = tree.statements[-1].body
            self.assertEqual([type(m) for m in body], [ast.DRCOp, ast.MacroCall, ast.UnaryOp])
            self.check(src)
        for after in ("STEP = COPY Metal", "RDB = COPY Metal", "WINDOW = COPY Metal"):
            src = pre+OP+"CMACRO WindowOf 12\n"+after
            tree, _ = self.trees(src)
            self.assertIsInstance(tree.statements[-1], ast.LayerAssignment)
            self.check(src)

    def test_documented_option_dependencies_and_conflicts(self):
        for tail, code, site in (
            ("CORNER", DEPENDENCY, "CORNER"), ("GRADIENT > 0 CORNER ABSOLUTE", None, ""),
            ("CENTERED 2", DEPENDENCY, "CENTERED 2"), ("INSIDE OF LAYER RegionId BY POLYGON", None, ""),
            ("EXTENDED", DEPENDENCY, "EXTENDED"),
            ("INSIDE OF LAYER RegionId BY RECTANGLE EXTENDED", None, ""),
            ("MAG 2", DEPENDENCY, "MAG 2"), ("RDB Case.Db MAG 2", None, ""),
            ("RDB Case.Db COMBINE > 0 CENTERS 1", "semantic.density.option_conflict", "COMBINE > 0"),
            ("ABSOLUTE", DEPENDENCY, "ABSOLUTE"),
        ):
            src = BASE+OP+tail
            self.trees(src)
            self.check(src, code, site)
        choices = BASE+'DMACRO ReportsIt { WINDOW 12 PRINT ONLY "Mixed.Txt" }\n'
        self.check(choices+OP+'CMACRO ReportsIt RDB "Mixed.Db"', "semantic.density.output", 'RDB "Mixed.Db"')
        pre = BASE+'DMACRO ReportGate { CORNER }\n'
        self.check(pre+OP+'CMACRO ReportGate GRADIENT > 0')
        self.check(pre+OP+'CMACRO ReportGate', DEPENDENCY, "CMACRO ReportGate")

    def test_conditional_definitions_against_truth_table(self):
        all_worlds = {0, 1, 2, 3}
        guards = (("", all_worlds), ("#IFDEF A", {1, 3}), ("#IFNDEF A", {0, 2}),
                  ("#IFDEF B", {2, 3}), ("#IFNDEF B", {0, 1}))
        for strict in (False, True):
            cases = []
            for (def_head, insufficient), (call_head, reachable) in product(guards, guards):
                defs = "DMACRO WindowOf { WINDOW 10 }\n"
                if def_head:
                    defs = def_head+"\n"+defs+"#ELSE\nDMACRO WindowOf { WINDOW 12 }\n#ENDIF\n"
                call = "CheckA { "+OP+"CMACRO WindowOf STEP 4 }\n"
                src = BASE+defs+(call_head+"\n"+call+"#ENDIF" if call_head else call)
                offset = src.rindex("4")
                want = [(BAD_STEP, "error" if strict or reachable <= insufficient else "warning", offset, offset+1)]
                cases.append((src, want if reachable & insufficient else []))
            check_matrix(self, cases, strict=strict)

    def test_macro_body_guard_uses_bound_parameter(self):
        pre = BASE+("DMACRO WindowOf Which State {\n#IFDEF Which State\n"
                    "WINDOW 10\n#ELSE\nWINDOW 12\n#ENDIF\n}\n")
        use = "CheckA { "+OP+"CMACRO WindowOf ModeKey Fast STEP 4 }\n"
        for condition, severity in (("#IFDEF ModeKey Slow", None), ("#IFNDEF ModeKey", None),
                                    ("#IFDEF ModeKey Fast", "error"), ("#IFDEF ModeKey", "warning")):
            src = pre+condition+"\n"+use+"#ENDIF"
            self.check(src, BAD_STEP if severity else None, "4", strict=False, severity=severity)

    def test_incomplete_or_disabled_macro_does_not_invent_missing_window(self):
        self.check(BASE+OP+"CMACRO UnknownSpec STEP 4", "semantic.macro.undefined", "CMACRO UnknownSpec")
        source = "LAYER Metal 1\nLAYER RegionId 2\n"+WINDOW+OP+"FMACRO WindowOf(10) STEP 4"
        self.check(source, "semantic.macro.fmacro_not_enabled", "FMACRO WindowOf(10)", strict=False, severity="warning")
