"""ERC option boundaries next to original layer declarations."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class ErcPathEdgeTests(CrossParserChecks):
    def test_incomplete_by_preserves_layer_declaration(self):
        setup = "LAYER CoreX::BaseX 17\n"
        for following in (["LAYER AliasX CoreX::BaseX"], ['LAYER "Alias Y" CoreX::BaseX 23'],
                          ["LAYER GroupX::AliasX +19"], ["LAYER AliasX 19", "AND 2 3"]):
            tail = " ".join(following)
            for gap in (" ", " // gap\n"):
                with self.subTest(tail=tail, gap=gap):
                    row = "ERC PATHCHK GROUND BY"
                    src = setup + row + gap + tail
                    self.check(src, "validation.parse_error", "BY")
                    tree, _ = parse_with_diagnostics(src)
                    _, bad, *kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual(bad.source_text, row)
                    self.assertIsInstance(kept[0], ast.LayerDef)
                    self.assertEqual([n.source_text for n in kept], following)

    def test_local_layer_options(self):
        for options in ("BY CELL PORTS ALSO", "FLAT NOFLOAT", "BREAK FILTERED EXCLUDE SUPPLY"):
            row = "ERC PATHCHK POWER BY LAYER " + options
            src = row + " LAYER AliasX 17"
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [row, "LAYER AliasX 17"])
            self.check(src)
