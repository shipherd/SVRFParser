from tests.parser_checks import CrossParserChecks


class GuardedExtractionPathTests(CrossParserChecks):
    def test_voltage_clause_follows_the_use_guard(self):
        src = ('LAYER M 1\n"Bad One" = NET M vdd\n'
               'X = DFM DV OVERRIDE M\n#IFDEF F\nSELECTED "bad one"\n'
               '#ELSE\nINVALID M\n#ENDIF\nY = COPY X\n')
        self.trees(src + "CONNECT Y")
        self.check(src + "#IFNDEF F\nCONNECT Y\n#ENDIF")
        self.check(src + "CONNECT Y", "semantic.connect.conditional_dependent_layer",
                   "Y", strict=False, severity="warning")
        self.check(src + "#IFDEF F\nCONNECT Y\n#ENDIF", "semantic.connect.dependent_layer", "Y")

    def test_quoted_alias_cycle_requires_mutually_exclusive_edges(self):
        src = ('LAYER M 1\n#IFDEF F\n"Route A" = NET M vdd\n#ELSE\n'
               '"Route A" = COPY X\n#ENDIF\nX = DFM DV OVERRIDE M\n'
               '#IFNDEF F\nINVALID M\n#ELSE\n#IFDEF G\nSELECTED "route a"\n'
               '#ELSE\nINVALID M\n#ENDIF\n#ENDIF\n')
        self.check(src + '#IFNDEF G\nCONNECT "X"\n#ENDIF')
        self.check(src + 'CONNECT "X"', "semantic.connect.conditional_dependent_layer",
                   '"X"', strict=False, severity="warning")
        self.check(src + '#IFDEF F\n#IFDEF G\nCONNECT "X"\n#ENDIF\n#ENDIF',
                   "semantic.connect.dependent_layer", '"X"')

    def test_rule_local_shadow_does_not_escape(self):
        src = ('LAYER M 1\n"Local Name" = COPY M\nR {\n'
               '"Local Name" = NET M vdd\nCOPY "LOCAL NAME"\n}\nCONNECT "Local Name"')
        self.check(src)
