"""POLYGON coordinates and original-layer operands."""

from tests.parser_checks import CrossParserChecks


class PolygonLayerRoleTests(CrossParserChecks):
    def test_coordinate_variables_and_original_layers(self):
        src = ("VARIABLE lo -2\nVARIABLE hi 5\nLAYER Wire 7\nLAYER Bundle Wire 8\n"
               "POLYGON lo 0 hi 4 7\nPOLYGON lo 0 hi 4 Wire\n"
               "POLYGON lo 0 hi 0 hi 4 lo 4 Bundle")
        for strict in (False, True):
            self.check(src, strict=strict)
            self.check("VARIABLE span 3\nLAYER span 9\nPOLYGON 0 0 span 4 span", strict=strict)

    def test_variable_is_not_a_layer_number_or_name(self):
        for strict in (False, True):
            for value in ("7", '"Wire"'):
                src = f"LAYER Wire 7\nVARIABLE target {value}\nPOLYGON 0 0 3 4 target"
                self.check(src, "semantic.layout_shape.original_layer", "target", strict)

    def test_unknown_coordinate_and_layer_keep_their_roles(self):
        for strict, severity in ((False, "warning"), (True, "error")):
            self.check("POLYGON missing 0 3 4 7", "semantic.reference.scalar_undefined",
                       "missing", strict, severity)
            self.check("POLYGON 0 0 3 4 missing", "semantic.reference.undefined",
                       "missing", strict, severity)
