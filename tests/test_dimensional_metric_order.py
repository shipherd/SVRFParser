"""Distance constraints can follow a metric without becoming filter operands."""

from tests.parser_checks import CrossParserChecks


class DimensionalMetricOrder(CrossParserChecks):
    def test_distance_after_metric(self):
        for fields in ("EXT 1 2", "INTERNAL 1", "ENC 1 2"):
            for metric in ("OPPOSITE", "SQUARE"):
                for gap in (" ", " // distance\r\n"):
                    with self.subTest(fields=fields, metric=metric, gap=gap):
                        row = fields + " " + metric + gap + ">= 2 < 4"
                        src = "R { " + row + " }\nNext { COPY 1 }"
                        tree, _ = self.trees(src)
                        self.check(src)
                        rule, following = tree.statements
                        op, = rule.body
                        self.assertEqual(op.modifiers, [metric])
                        self.assertEqual([c.source_text for c in op.constraints], [">= 2", "< 4"])
                        self.assertEqual(following.source_text, "Next { COPY 1 }")

    def test_angle_comparison_belongs_to_filter(self):
        op = "EXT 1 2 OPPOSITE < 2 ABUT < 45"
        tree, _ = self.trees("R { " + op + " }")
        operation, = tree.statements[0].body
        self.assertEqual([c.source_text for c in operation.constraints], ["< 2"])
        self.assertEqual(operation.modifiers, ["OPPOSITE", "ABUT<45"])
        missing = "EXT 1 2 ABUT < 45"
        self.check("R { " + missing + " }", "semantic.drc.missing_constraint", missing)
