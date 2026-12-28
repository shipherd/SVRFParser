from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class ExternalMeasureAll(CrossParserChecks):
    def test_external_spans(self):
        for name in ("EXT", "EXTERNAL"):
            with self.subTest(name=name):
                src = f"{name} alpha < 3\n{name} alpha beta >= 2 < 9 MeAsUrE aLl"
                tree, _ = self.trees(src)
                single, pair = tree.statements
                self.assertEqual((single.op, pair.op), ("EXT", "EXT"))
                self.assertEqual((len(single.operands), len(pair.operands)), (1, 2))
                self.assertEqual(single.modifiers, [])
                self.assertEqual([c.source_text for c in single.constraints], ["< 3"])
                self.assertEqual([c.source_text for c in pair.constraints], [">= 2", "< 9"])
                option, = pair.modifiers
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.arguments), ("MEASURE ALL", []))
                self.assertEqual((option.start_offset, option.end_offset), (src.index("MeAsUrE"), len(src)))
                self.assertEqual(pair.end_offset, option.end_offset)

    def test_wrapped_option_between_filters(self):
        src = "ext alpha beta < 3 opposite\nmeasure\nall not connected"
        tree, _ = self.trees(src)
        op, = tree.statements
        metric, option, negation, connectivity = op.modifiers
        self.assertEqual((metric, negation, connectivity), ("OPPOSITE", "NOT", "CONNECTED"))
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.source_text), ("MEASURE ALL", "measure\nall"))

    def test_layer_names_and_following_definitions(self):
        src = "ext measure all < 3\nmeasure = copy alpha\nall = copy beta"
        tree, _ = self.trees(src)
        op, first, second = tree.statements
        self.assertEqual([layer.name for layer in op.operands], ["MEASURE", "ALL"])
        self.assertEqual(op.modifiers, [])
        self.assertEqual((first.name, second.name), ("MEASURE", "ALL"))
