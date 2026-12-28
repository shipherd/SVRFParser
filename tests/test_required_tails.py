"""Required operation inputs, bracketed directives and diagnostic multiplicity."""

from tests.parser_checks import CrossParserChecks, check_matrix


class RequiredTails(CrossParserChecks):
    def test_missing_fields_and_recovery(self):
        for op, code in (
            ("DENSITY 1", "missing_constraint"), ("DENSITY > .25", "missing_operand"),
            ("EXPAND EDGE", "missing_operand"), ("EXPAND EDGE 1", "missing_modifier"),
            ("EXPAND EDGE 1 EXTEND BY 2", "missing_modifier"),
            ("DFM NARAC", "missing_operand"), ("DFM NARAC 1", "missing_modifier"),
        ):
            with self.subTest(op=op):
                self.check("Q = " + op + "\nNextQ = COPY 1", "semantic.drc." + code, op)
        self.check('Q = DFM NARAC 1 2 BY "ScoreQ"', "semantic.dfm_narac.arity", "2")
        duplicate = 'DFM NARAC 1 BY "ScoreQ" BY "OtherQ"'
        self.check("Q = " + duplicate, "semantic.dfm.narac_property", duplicate)

    def test_bracketed_directives(self):
        for row in ("DFM FUNCTION", "RESISTANCE CONNECTION", "RESISTANCE CONNECTION 1 2"):
            self.check(row, "semantic.directive.missing_argument", row)
        for row in ("DFM FUNCTION NameQ", "DFM FUNCTION [ ]", "RESISTANCE CONNECTION 1 2 (1 2)",
                    "RESISTANCE CONNECTION 1 2 3", "RESISTANCE CONNECTION 1 2 []"):
            self.check(row, "semantic.directive.argument_shape", row)

    def test_expansion_shorthand_and_endpoint_extension(self):
        for opts in ("BY 1", "BY FACTOR 0.5", "BY 2 EXTEND BY -1", "IN BY 2 OUT BY FACTOR 3"):
            self.check("Q = EXPAND EDGE 1 " + opts)
        for opts in ("IN BY 1 BY 2", "BY 2 OUT BY 1", "OUT BY 2 OUT BY FACTOR 3"):
            op = "EXPAND EDGE 1 " + opts
            self.check("Q = " + op, "semantic.expand_edge.direction", op)
        self.check("Q = EXPAND EDGE 1 IN BY -1", "semantic.expand_edge.distance", "-1")

    def test_valid_arguments(self):
        for row in (
            "DFM FUNCTION [ FnQ ( double ArgQ ) ArgQ * 2 ]",
            "RESISTANCE CONNECTION 1 2 [ 0 2 ]",
            "RESISTANCE CONNECTION VIANAME ViaQ [ 1 2 ]",
            "RESISTANCE CONNECTION MetalQ TopQ VIANAME ViaQ [ 1 2 ]",
            "Q = DENSITY 1 > .5", "Q = EXPAND EDGE 1 IN BY 2 OUT BY 3",
            "Q = EXPAND EDGE OUTSIDE BY FACTOR 2 (1 OR 2) CORNER FILL",
            'PropsQ = DFM PROPERTY 1 [ ScoreQ = AREA() ]\nQ = DFM NARAC PropsQ BY "ScoreQ"',
        ):
            with self.subTest(row=row):
                self.check(row)
                self.trees(row)

    def test_voltage_variants_have_one_operand_diagnostic(self):
        missing = "semantic.drc.missing_operand"
        cases = []
        for op, extra in (
            ("DFM DV OVERRIDE", ()),
            ("DFM DV INTERACT", ("semantic.dv.parameters",)),
            ("DFM DV ANALYZE", ("semantic.drc.missing_modifier",)),
            ("DFM DV", ("semantic.dv.distance", "semantic.dv.parameters")),
            ("DENSITY", ("semantic.drc.missing_constraint",)),
        ):
            src = "Q = " + op
            cases.append((src, sorted((key, "error", 4, len(src)) for key in (missing, *extra))))
        check_matrix(self, cases, strict=True)
