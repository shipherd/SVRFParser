from tests.parser_checks import CrossParserChecks


MODELS = ("RESISTANCE RHO WireQ", "RESISTANCE SHEET WireQ", "RESISTANCE DEVICE_SEED WireQ GateQ")


class ResistanceFields(CrossParserChecks):
    def test_multiline_models_preserve_next_statement(self):
        for head in MODELS:
            with self.subTest(head=head):
                src = head + "\n [ 2.3e-2 0 ]\nLAYER NextQ 9"
                self.check(src)
                tree, _ = self.trees(src)
                model, following = tree.statements
                self.assertEqual(model.arguments[-1].text, "[ 2.3e-2 0 ]")
                self.assertEqual(following.name, "NEXTQ")

    def test_coefficient_count(self):
        for head in MODELS:
            with self.subTest(head=head):
                self.check(head + " [ 7 ]")
                self.check(head, "semantic.directive.argument_shape", head)
                for block in ("[ ]", "[ 1 0 2 ]"):
                    self.check(head + " " + block, "semantic.directive.argument_shape", block)
                src = head + " [ 1 0 ] [ 2 0 ]"
                self.check(src, "semantic.directive.argument_shape", src)

    def test_sheet_temperature_coefficients(self):
        sheet = "RESISTANCE SHEET WireQ "
        for block in ("[1 0 -0.003 0.0002]", "[1 0 [-0.003 0.0002]]"):
            self.check(sheet + block + '\nPEX NETLIST "TestQ" HSPICE SOURCENAMES TCOEFF')
        for block in ("[1 0 [0.002]]", "[1 [0 0.001 0.002]]", "[1 0 1 2 3]"):
            self.check(sheet + block, "semantic.directive.argument_shape", block)
        block = "[1 0 0.003 0.004]"
        for head in (MODELS[0], MODELS[2]):
            self.check(head + " " + block, "semantic.directive.argument_shape", block)

    def test_coefficient_ranges(self):
        for head in MODELS:
            with self.subTest(head=head):
                for block in ("[ -0.25 0 ]", "[ 0 -1 ]", "[ - 2 0 ]"):
                    self.check(head + " " + block, "semantic.directive.invalid_value", block)
        self.check("RESISTANCE DEVICE_SEED WireQ GateQ [ 2 -0 ]")
        self.check("RESISTANCE DEVICE_SEED WireQ GateQ [ 2 0.1 ]",
                   "semantic.directive.invalid_value", "[ 2 0.1 ]")
