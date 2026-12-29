from tests.parser_checks import CrossParserChecks


class FillWindowChecks(CrossParserChecks):
    def test_property_fill_step_is_not_a_window_step(self):
        head = "DFM SPEC FILL SpecQ "
        area = "INSIDE OF PROPLAYER ZoneQ GLOBALXY "
        primitive = 'RECTFILL "box" 0 0 1 1 DISPLACE "dx" "dy" STEP "sx" "sy" OFFSET "size"'
        layer = "LAYER ZoneQ 1\n"
        source = head + area + primitive
        self.check(layer + source)
        self.trees(layer + source)
        self.check(source, "semantic.reference.undefined", "ZoneQ")
        for body, value in ((area + primitive.replace('"sx"', "PitchQ"), "PitchQ"),
                            ('WINDOW 10 STEP "pitch" ' + area + primitive, '"pitch"'),
                            ('RECTFILL 0 0 1 1 STEP "pitch"', '"pitch"')):
            with self.subTest(body=body):
                self.check(layer + head + body, "semantic.reference.scalar_undefined", value)

    def test_implicit_fill_layer_is_local_to_the_density_expression(self):
        src = ("LAYER WireQ 9\nDFM SPEC FILL SpecQ WireQ "
               "[ (AREA(WireQ) + AREA(_FILL_)) / AREA() ] < 0.5 TOMAX WINDOW 4 4")
        self.check(src)
        self.check(src.replace("_FILL_", "MissingQ"), "semantic.reference.scalar_undefined", "MissingQ")
        self.check(src + "\nNextQ = COPY _FILL_", "semantic.reference.undefined", "_FILL_")

    def test_window_steps(self):
        prefix = "DFM SPEC FILL SpecQ "
        for fields in ("WINDOW 2", "WINDOW 6 8 STEP 2 BACKUP WRAP", "WINDOW 0.3 STEP 0.1",
                       "GWINDOW 5 6 STEP 2 3", "WINDOW 4 8 STEP 2 4", "RECTFILL 0 0 1 1 STEP 3"):
            with self.subTest(fields=fields):
                self.check(prefix + fields)
                self.trees(prefix + fields)
        for fields, code, site in (
            ("WINDOW", "semantic.directive.argument_shape", "WINDOW"),
            ("WINDOW 2 STEP", "semantic.directive.argument_shape", "STEP"),
            ("WINDOW 2 3 4", "semantic.directive.argument_shape", "4"),
            ("GWINDOW 2 STEP 3", "semantic.dfm_fill.step", "3"),
            ("WINDOW 6 7 STEP 2", "semantic.dfm_fill.step", "2"),
            ("WINDOW 6 STEP 2 4", "semantic.dfm_fill.step", "4"),
            ("WINDOW 0", "semantic.dfm_fill.dimension", "0"),
            ("WINDOW 4 STEP -1", "semantic.dfm_fill.dimension", "-1"),
        ):
            with self.subTest(fields=fields):
                self.check(prefix + fields, code, site)

    def test_window_variables(self):
        row = "DFM SPEC FILL SpecQ WINDOW 6 STEP PitchQ"
        self.check("VARIABLE PitchQ 3\n" + row)
        self.check("VARIABLE PitchQ 4\n" + row, "semantic.dfm_fill.step", "PitchQ")
        self.check("VARIABLE PitchQ ENVIRONMENT\n" + row)
