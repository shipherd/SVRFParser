"""The optimizer pair belongs to OPTIMIZE, not FILL or OPTIMIZE DATA."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER GuardQ 1\nLAYER MetalQ 2\nLAYER FillQ 3\n"
HEAD = 'DFM SPEC OPTIMIZE "PlanQ" '
INPUTS = "GUARDED GuardQ OPTIMIZABLE MetalQ "
PAIR = 'OPTIMIZER "LocalQ" "GlobalQ"'
ORDER = "semantic.dfm_optimize.clause_order"
NAME = "semantic.dfm_optimize.optimizer"
COUNT = "semantic.dfm_optimize.layers"


class OptimizeSpecificationTests(CrossParserChecks):
    def test_names_and_roundtrip(self):
        for row in (HEAD + INPUTS + PAIR,
                    HEAD + "BALANCE " + INPUTS + "FillQ " + PAIR,
                    HEAD + INPUTS + PAIR + " PROPLAYER FillQ AVG",
                    HEAD + INPUTS + PAIR.replace(" ", "\n")):
            with self.subTest(row=row):
                self.check(LAYERS + row)
                tree, _ = self.trees(LAYERS + row)
                clause = tree.statements[-1].body[2]
                self.assertEqual([a.value for a in clause.arguments[:2]], ["LocalQ", "GlobalQ"])

    def test_legacy_single_name_still_parses(self):
        row = 'OPTIMIZER "LocalQ"'
        source = LAYERS + HEAD + INPUTS + row
        self.trees(source)
        self.check(source, NAME, row)

    def test_optimizer_operands(self):
        self.check(LAYERS + HEAD + INPUTS + "OPTIMIZER", "validation.parse_error")
        self.check(LAYERS + 'DFM SPEC OPTIMIZE PlanQ ' + INPUTS + PAIR, "validation.parse_error", "PlanQ")
        for tail, field in (('LocalQ "GlobalQ"', "LocalQ"), ('"LocalQ" GlobalQ', "GlobalQ"),
                            ('"LocalQ" ""', '""'), ('"LocalQ" "GlobalQ" "ExtraQ"', '"ExtraQ"')):
            with self.subTest(tail=tail):
                self.check(LAYERS + HEAD + INPUTS + "OPTIMIZER " + tail, NAME, field)

    def test_required_layers_and_order(self):
        self.check(LAYERS + HEAD + "BALANCE " + INPUTS + PAIR, COUNT, "OPTIMIZABLE MetalQ")
        self.check(LAYERS + HEAD + "GUARDED OPTIMIZABLE MetalQ " + PAIR, COUNT, "GUARDED")
        for tail in ("OPTIMIZABLE MetalQ " + PAIR, INPUTS.rstrip(), INPUTS + PAIR + " " + PAIR):
            with self.subTest(tail=tail):
                self.check(LAYERS + HEAD + tail, ORDER, HEAD + tail)

    def test_conditionals_require_an_optimizer_on_both_paths(self):
        prefix = HEAD + INPUTS + "\n#IFDEF OPTION_Q\n" + PAIR
        good = LAYERS + prefix + "\n#ELSE\n" + PAIR + "\n#ENDIF"
        self.check(good)
        self.trees(good)
        bad = prefix + "\n#ENDIF"
        self.check(LAYERS + bad, ORDER, bad)

    def test_missing_optimizer_preserves_next_statement(self):
        src = LAYERS + HEAD + INPUTS + "OPTIMIZER\nNextQ = COPY GuardQ"
        self.check(src, "validation.parse_error", "NextQ")
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertTrue(diagnostics)
        self.assertIsInstance(tree.statements[-1], ast.LayerAssignment)
        self.assertEqual(tree.statements[-1].name, "NEXTQ")
