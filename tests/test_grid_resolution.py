"""Grid steps and boundaries shared with input control statements."""

from svrf_parser import ast, parse
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks


class GridResolutionTests(CrossParserChecks):
    def test_named_layers_and_multiline_steps(self):
        src = ('LAYER "007" 7\nLAYER Chip::Top 9\nRESOLUTION 2\n'
               'LAYER // layers\nRESOLUTION "007" Chip::Top +3\n4\nKeep = COPY 7')
        tree, _ = self.trees(src)
        self.check(src)
        _, _, default, override, after = tree.statements
        self.assertEqual(default.arguments[0].value, 2)
        quoted, named, x, y = override.arguments
        self.assertEqual((quoted.value, named.name, x.value, y.value), ("007", "CHIP::TOP", 3, 4))
        for node, word in zip(override.arguments, ('"007"', 'Chip::Top', '+3', '4'), strict=True):
            self.assertEqual(node.source_text, word)
        self.assertEqual(after.name, "KEEP")

    def test_grid_literals(self):
        for value in ("0", "-2", "0.5", '"3"'):
            with self.subTest(value=value):
                src = "RESOLUTION 8 " + value
                self.trees(src)
                self.check(src, "semantic.directive.invalid_value", value)
        self.check("RESOLUTION 1 2 3", "semantic.directive.invalid_value", "3")
        self.check("RESOLUTION", "semantic.directive.missing_argument", "RESOLUTION")
        for tail in ("A", "A B", "1 5", "A 2 5 7", "4 A 5"):
            src = "LAYER RESOLUTION " + tail
            self.check(src, "semantic.directive.argument_shape", src)

    def test_grid_variables(self):
        tree = parse("LAYER A 1 LAYER B 2 VARIABLE StepX 4 VARIABLE StepY 5\n"
                     "LAYER RESOLUTION A B 4\nLAYER RESOLUTION A StepX StepY", strict=True)
        contexts = annotate_expression_contexts(tree)
        for node, expected in zip(tree.statements[-2:], (["layer", "layer", "scalar"],
                                                        ["layer", "scalar", "scalar"]), strict=True):
            self.assertEqual([contexts.semantic_context_for(x) for x in node.arguments], expected)
        src = "LAYER Foil 1\nVARIABLE StepX 4\nVARIABLE StepY 8\n"
        for steps in ("StepX", "StepX StepY", "StepX 8", "4 StepY"):
            with self.subTest(steps=steps):
                deck = src + "RESOLUTION " + steps + "\nLAYER RESOLUTION Foil " + steps
                self.trees(deck)
                self.check(deck)
        for head in ("RESOLUTION", "LAYER RESOLUTION Foil"):
            deck = "LAYER Foil 4\nVARIABLE PitchX 1.5\n" + head + " PitchX 5"
            self.check(deck, "semantic.directive.invalid_value", "PitchX")

    def test_origin_and_references(self):
        self.check("Derived = COPY 7\nLAYER RESOLUTION Derived 3",
                   "semantic.layer_resolution.original_layer", "Derived")
        self.check("LAYER Wire 3\nLAYER RESOLUTION Wire Lost 2",
                   "semantic.layer_resolution.unknown_layer", "Lost")
        self.check('LAYER RESOLUTION "" 3', "semantic.directive.invalid_value", '""')
        self.check("LAYER RESOLUTION::Pin 7\nLAYER RESOLUTION RESOLUTION::Pin 4")

    def test_branch_duplicates(self):
        self.check("RESOLUTION 4 RESOLUTION 2", "semantic.resolution.duplicate", "RESOLUTION 2")
        prefix = "LAYER Foil 1\nLAYER Film 2\n"
        self.check(prefix + 'LAYER RESOLUTION Foil Film 4 LAYER RESOLUTION "foil" 6',
                   "semantic.resolution.duplicate", '"foil"')
        self.check(prefix + "LAYER RESOLUTION Foil foil 3", "semantic.resolution.duplicate", "foil")
        branches = ("#IFDEF FastGrid\nRESOLUTION 2\nLAYER RESOLUTION Foil 3\n"
                    "#ELSE\nRESOLUTION 4\nLAYER RESOLUTION Foil 6\n#ENDIF\n")
        self.check(prefix + branches)
        self.check(prefix + branches + "LAYER RESOLUTION Foil 7", "semantic.resolution.duplicate", "Foil")
        partial = "#IFDEF FastGrid\nRESOLUTION 2\n#ENDIF\nRESOLUTION 4"
        self.check(partial, "semantic.resolution.duplicate", "RESOLUTION 4", strict=False, severity="warning")
        self.check(partial, "semantic.resolution.duplicate", "RESOLUTION 4")

    def test_recovery_and_qualified_names(self):
        for bad in ("LAYER RESOLUTION Chip::", "RESOLUTION [ X = 2 ]", "LAYER RESOLUTION A -"):
            with self.subTest(bad=bad):
                src = bad + "\nKeep = COPY 6"
                tree = parse(src)
                self.assertIsInstance(tree.statements[0], ast.ErrorNode)
                self.assertEqual(tree.statements[-1].name, "KEEP")
        for head in ("RESOLUTION 3", "LAYER RESOLUTION Foil 4"):
            tree, _ = self.trees(head + " AND A B")
            self.assertEqual(tree.statements[0].source_text, head)

    def test_neighbouring_directives(self):
        for op, control in (("PATHCHK POWER", "EXCLUDE SKEW Mask"),
                            ("PATHCHK POWER EXCLUDE SUPPLY", "EXCLUDE CELL CellX"),
                            ("NET AREA RATIO Rail > 1", "DRC NAR RDB DETAILED YES")):
            for gap in (" ", "\n"):
                with self.subTest(op=op, gap=gap):
                    tree, _ = self.trees(op + gap + control)
                    self.assertEqual([n.source_text for n in tree.statements], [op, control])
        tree, _ = self.trees('EXCLUDE SKEW Mask MASK SVDB DIRECTORY "db" CCI')
        self.assertEqual(tree.statements[0].arguments[0].name, "MASK")
