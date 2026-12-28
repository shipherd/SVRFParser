"""Cross-family reference, layer-kind and dimension checks."""

from tests.parser_checks import CrossParserChecks


class DfmGeometryChecks(CrossParserChecks):
    prefix = "LAYER Metal 1\nSides = DFM OR EDGE Metal\nVARIABLE SelectMode 1\nResult = DFM "

    def test_dimension_domains(self):
        cases = (
            ("CIRCLE GENERATE Metal 0", "circle.vertices", "0"),
            ("CIRCLE GENERATE Metal 2.5", "circle.vertices", "2.5"),
            ("DENSITY Metal >= 1 WINDOW 0", "density.dimension", "0"),
            ("DENSITY Metal >= 1 WINDOW 4 STEP 0", "density.dimension", "0"),
            ("SEGMENT Sides 2 (-1)", "segment.range", "(-1)"),
            ("SEGMENT Sides 2 1 DISTRIBUTE SelectMode", "geometry.distribute", "SelectMode"),
            ("STRIPE Metal 2 3 VERTICAL DISTRIBUTE 7", "geometry.distribute", "7"),
            ("CLASSIFY Metal PROPERTY ratio RELATIVE (-1)", "classify.tolerance", "(-1)"),
        )
        for command, suffix, site in cases:
            with self.subTest(command=command):
                source = self.prefix + command
                self.trees(source)
                self.check(source, "semantic.dfm_" + suffix, site)

    def test_legal_values(self):
        for command in ("CIRCLE GENERATE Metal 5", "SEGMENT (Sides) 2.5",
                        "STRIPE Metal 2 3 VERTICAL DISTRIBUTE SelectMode",
                        "DENSITY Metal >= 0 WINDOW 1 STEP 1", "CLASSIFY Metal PROPERTY ratio ABSOLUTE 0"):
            with self.subTest(command=command):
                self.check(self.prefix + command)

    def test_proven_input_kinds(self):
        self.check(self.prefix + "SEGMENT Metal 3", "semantic.dfm_segment.layer_kind", "Metal")
        self.check(self.prefix + "JOGCLEAN Sides JOGX 1 JOGY 2", "semantic.dfm_geometry.layer_kind", "Sides")
        self.check(self.prefix + "SEGMENT Sides 2\nMore = DFM SEGMENT Result 3")

    def test_option_reference_roles(self):
        self.check(self.prefix + "TRANSFORM Metal INPLACE CLUSTER Unknown", "semantic.reference.undefined", "Unknown")
        self.check(self.prefix + 'CREATE LAYER POLYGONS [3 0 0 2 0 2 3 CELL "Top"]')
