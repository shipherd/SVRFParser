"""Literal precision and statement boundaries for original-layout grids."""

from tests.parser_checks import CrossParserChecks


class LayerResolutionEdgeTests(CrossParserChecks):
    grids = ("RESOLUTION", "LAYER Metal 9\nLAYER RESOLUTION Metal")

    def test_fractional_and_out_of_range_steps(self):
        for grid in self.grids:
            for step in ("0.99999999999999999", "+1.00000000000000001",
                         "9007199254740992.5", "100000000000000001e-17",
                         "1e309", "-1e309", "1e-400"):
                with self.subTest(grid=grid, step=step):
                    self.check(grid + " 4 " + step, "semantic.directive.invalid_value", step)

    def test_exact_steps_before_prefix_commands(self):
        for grid in self.grids:
            for command in ("AREA 7 > 4", "AND 7 8", "COPY 7", "FLAG OFFGRID YES"):
                with self.subTest(grid=grid, command=command):
                    src = grid + " +2.50e1 300e-2 " + command
                    tree, _ = self.trees(src)
                    self.check(src)
                    directive, after = tree.statements[-2:]
                    self.assertEqual([a.value for a in directive.arguments[-2:]], [25, 3])
                    self.assertEqual(after.source_text, command)

    def test_postfix_input_is_not_a_step(self):
        for grid in self.grids:
            for steps in ("2", "2 3", "Grid"):
                for command in ("7 AREA > 4", "7 WITH WIDTH > 1", '7 NET "Pin"', "7 COPY"):
                    with self.subTest(grid=grid, steps=steps, command=command):
                        src = "VARIABLE Grid 5\n" + grid + " " + steps + " " + command
                        tree, _ = self.trees(src)
                        self.check(src)
                        self.assertEqual(tree.statements[-1].source_text, command)
