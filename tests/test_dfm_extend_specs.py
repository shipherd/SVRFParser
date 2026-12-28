"""Scope and diagnostic sites for external DFM EXTEND specifications."""

from tests.parser_checks import CrossParserChecks


_UNKNOWN = "semantic.dfm_extend.unknown_spec"
_CONDITIONAL = "semantic.dfm_extend.conditional_spec"
_DECL = "DFM SPEC EXTEND PlanX"
_USE = "Result = DFM EXTEND PlanX"


class DfmExtendSpecTests(CrossParserChecks):
    def test_forward_and_qualified_names(self):
        self.check(_USE + '\nDFM SPEC EXTEND "planx"')
        body = _DECL + ' HORIZONTAL GAP ONLY EXTENDABLE Metal\nResult = DFM EXTEND "PLANX"'
        self.check("LAYER Metal 1\n" + body)
        self.check(body, "semantic.reference.undefined", "Metal")
        self.check('DFM SPEC EXTEND "Mixed Plan"\nResult = DFM EXTEND "mixed plan"')
        self.check("DFM SPEC EXTEND Lib::GroupX:PlanX\nResult = DFM EXTEND lib::groupx:planx")
        self.check("DFM SPEC EXTEND Lib::PlanX\nResult = DFM EXTEND Lib", _UNKNOWN, "Lib")

    def test_one_diagnostic_per_name_not_per_color(self):
        name = '"Missing Plan"'
        src = f"First = DFM EXTEND {name} COLOR_A\nSecond = DFM EXTEND {name} COLOR_B"
        for strict, severity in ((False, "warning"), (True, "error")):
            self.check_diagnostics(src, [(_UNKNOWN, severity, i, i + len(name))
                                         for i in (src.index(name), src.rindex(name))], strict)

    def test_distinct_namespace(self):
        self.check("LAYER PlanX 1\n" + _USE, _UNKNOWN, "PlanX")
        self.check("DFM SPEC FILL PlanX\n" + _USE, _UNKNOWN, "PlanX")
        self.check(_DECL + "\nResult = DFM EXTEND Other::PlanX", _UNKNOWN, "Other::PlanX")
        self.check("DFM SPEC EXTEND", "semantic.directive.missing_argument", "DFM SPEC EXTEND")

    def test_branch_coverage(self):
        guarded = "#IFDEF MODE\n" + _DECL + "\n"
        self.check(guarded + _USE + "\n#ENDIF")
        self.check(guarded + "#ELSE\n" + _DECL + "\n#ENDIF\n" + _USE)
        self.check(guarded + "#ELSE\n" + _USE + "\n#ENDIF", _UNKNOWN, "PlanX")
        for strict, severity in ((False, "warning"), (True, "error")):
            self.check(guarded + "#ENDIF\n" + _USE, _CONDITIONAL, "PlanX", strict, severity)

    def test_macro_scope_and_dynamic_names(self):
        self.check("DMACRO MakeOne PlanX {\n" + _USE + " COLOR_B\n}")
        self.check('Result = DFM EXTEND "$PlanX"')
        self.check("DMACRO MakeOne {\n" + _USE + "\n}\n" + _DECL)
        local = "DMACRO MakeOne {\n" + _DECL + "\n" + _USE + "\n}"
        self.check(local + "\nOther = DFM EXTEND PlanX", _UNKNOWN, "PlanX")
