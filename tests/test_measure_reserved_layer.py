"""A bare LAYER cannot stand in for a required dimensional input."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class MeasureReservedLayer(CrossParserChecks):
    def test_reserved_operand_before_comparison(self):
        for head in ("EXTERNAL", "EXT", "INTERNAL", "INT", "ENCLOSURE", "ENC 1"):
            for tail in ("< 3", " // bound\r\n == 2", " >= 1 < 4"):
                with self.subTest(head=head, tail=tail):
                    self.check(f"CheckQ {{ {head} LaYeR{tail} }}", "validation.parse_error", "LaYeR")
        self.check("EXTERNAL layer < PitchQ * 2", "validation.parse_error", "layer")

    def test_quoted_and_ordinary_names(self):
        for head in ("EXTERNAL", "INT", "ENCLOSURE 1"):
            for name in ('"LAYER"', "WireQ"):
                with self.subTest(head=head, name=name):
                    src = f"LAYER {name} 2\nVARIABLE PitchQ 1\nCheckQ {{ {head} {name} < PitchQ * 2 }}"
                    self.check(src)
                    tree, _ = self.trees(src)
                    op, = tree.statements[-1].body
                    self.assertEqual(op.operands[-1].source_text, name)
                    self.assertEqual([c.source_text for c in op.constraints], ["< PitchQ * 2"])
        self.check('CheckQ { EXT "layer" < 3 }', "semantic.reference.undefined", '"layer"')

    def test_shielding_filter(self):
        for head in ("EXT 1", "INTERNAL 1", "ENC 1 2"):
            with self.subTest(head=head):
                src = f"CheckQ {{ {head} < 3 EXCLUDE SHIELDED BY LAYER 4 }}"
                self.check(src)
                tree, _ = self.trees(src)
                op, = tree.statements[0].body
                self.assertTrue(op.source_text.endswith("BY LAYER 4"))

    def test_following_layer_declaration(self):
        for head in ("EXT", "INT", "ENC 1"):
            with self.subTest(head=head):
                src = f"ResultQ = {head}\nLAYER WireQ 1"
                tree, _ = self.trees(src)
                assignment, definition = tree.statements
                self.assertEqual(assignment.expression.source_text, head)
                self.assertIsInstance(definition, ast.LayerDef)
                start = src.index(head)
                self.check_diagnostics(src, [
                    ("semantic.drc.missing_" + field, "error", start, start + len(head))
                    for field in ("operand", "constraint")
                ])
