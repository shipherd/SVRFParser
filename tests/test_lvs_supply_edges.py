"""Supply declaration boundaries and equivalent net patterns."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class LvsSupplyDeclarationEdges(CrossParserChecks):
    def test_equivalent_wildcards_preserve_spelling(self):
        for first, second in (("POWER", "GROUND"), ("GROUND", "POWER")):
            src = f'LVS {first} NAME "Bus??Tap???"\nLVS {second} NAME bus?tap?'
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[0].arguments[0].value, "Bus??Tap???")
            self.assertEqual(tree.statements[1].arguments[0].name, "bus?tap?")
            self.check(src, "semantic.lvs_supplies.conflict", "bus?tap?")
            self.check(src + "\nLVS COMPARE CASE NAMES")
            self.check(src.replace("bus?tap?", "bus?tap?x"))

    def test_quoted_variable_and_case_sensitive_pattern(self):
        src = ('VARIABLE Rails "Top??" "Other"\nLVS POWER NAME "Rails"\n'
               "LVS GROUND NAME 'Top?'\nLVS COMPARE CASE NAMES")
        self.trees(src)
        self.check(src, "semantic.lvs_supplies.conflict", "'Top?'")

    def test_numeric_system_value_in_string_slot(self):
        for role in ("POWER", "GROUND"):
            src = f'VARIABLE ScaleA $precision_N\nLVS {role} NAME "ScaleA"'
            self.check(src, "semantic.lvs_supplies.net_variable", '"ScaleA"')
            self.check(src.replace("$precision_N", '"$precision_N"'))

    def test_spaced_dangling_qualifier_preserves_command(self):
        for suffix, following in ((":", "LVS GROUND NAME LowRail"),
                                  ("::", "LVS CELL SUPPLY NO"),
                                  ("::", "LVS ABORT ON SUPPLY SHORT YES")):
            bad = "LVS POWER NAME HighRail " + suffix
            src = bad + " /* gap */ " + following
            self.check(src, "validation.parse_error", suffix)
            tree, _ = parse_with_diagnostics(src)
            error, kept = tree.statements
            self.assertIsInstance(error, ast.ErrorNode)
            self.assertEqual((error.source_text, kept.source_text), (bad, following))
        self.trees('LVS GROUND NAME BlockA :: "LVS" LVS POWER NAME HighRail')

    def test_spaced_qualifier_in_following_definition(self):
        row = "LVS POWER NAME HighRail"
        following = "BlockA :: PortA = COPY 1"
        tree, _ = self.trees(row + " " + following)
        self.assertEqual([n.source_text for n in tree.statements], [row, following])
