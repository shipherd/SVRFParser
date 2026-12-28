from tests.parser_checks import CrossParserChecks


LOAD = "PERC LOAD Worker SELECT "
GROUP = 'PERC GROUP INIT::Pins pkg::One pkg::Two\n'
DUPLICATE = "semantic.perc.duplicate_selection"
UNKNOWN = "semantic.perc.unselected_procedure"


class PercLoadSelection(CrossParserChecks):
    def test_names_distinct_from_clauses(self):
        for separator in ("::", "\n:: ", " ::\n"):
            src = GROUP + LOAD + "INIT" + separator + 'Pins SELECTTYPE INFO pkg::One'
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[1].body[1].value, "INIT::Pins")
            self.check(src)
        self.check(LOAD + "One one SELECTTYPE INFO one\nSELECT::Layer = COPY 1")
        self.check(LOAD + "One\nPERC LOAD Elsewhere SELECT One")

    def test_membership_and_expansion(self):
        self.check(GROUP + LOAD + "INIT::Pins PARALLEL (INIT::Pins)", DUPLICATE, "INIT::Pins")
        self.check(LOAD + "pkg::One pkg::Two SELECTTYPE INFO INIT::Pins\n" + GROUP)
        self.check(GROUP + LOAD + "pkg::One SELECTTYPE INFO INIT::Pins", UNKNOWN, "INIT::Pins")
        self.check(GROUP + "PERC GROUP Extra pkg::One\n" + LOAD + "INIT::Pins Extra SELECTTYPE INFO Extra")
        self.check(LOAD + "one (two one)", DUPLICATE, "one")
        self.check(LOAD + "ns::One SELECTTYPE INFO ns::one", UNKNOWN, "ns::one")
        self.check(LOAD + "One SELECTTYPE Other One", "semantic.directive.invalid_value", "SELECTTYPE Other")
        for text, site in (("()", "()"), ("PARALLEL ( )", "( )")):
            self.check(LOAD + text, "semantic.directive.missing_argument", site)
        self.check(LOAD + '""', "semantic.directive.invalid_value", '""')

    def test_branch_local_selection(self):
        src = LOAD + "\n#IFDEF Mode\nINIT::Pins\n#ELSE\npkg::One\n#ENDIF\n"
        self.check(GROUP + src + "SELECTTYPE INFO pkg::One")
        self.check(GROUP + src + "SELECTTYPE INFO pkg::Two", UNKNOWN, "pkg::Two",
                   strict=False, severity="warning")
        self.check(GROUP + src + "pkg::One", DUPLICATE, "pkg::One", strict=False, severity="warning")
        self.check(GROUP + src + "#IFNDEF Mode\npkg::Two\n#ENDIF")
        self.check("#IFDEF Mode\n" + GROUP + "#ENDIF\n" + LOAD + "INIT::Pins SELECTTYPE INFO pkg::One",
                   UNKNOWN, "pkg::One", strict=False, severity="warning")

    def test_missing_pattern_preserves_statement(self):
        src = "PERC LOAD Worker PATTERN\nLAYER Keep 2"
        self.check(src, "semantic.directive.missing_argument", "PATTERN")
        self.assertEqual(self.trees(src)[0].statements[-1].name, "KEEP")
