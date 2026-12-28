"""Distinguish marker modes from adjacent commands and layer operands."""

from tests.parser_checks import CrossParserChecks


class PexMarkerBoundaries(CrossParserChecks):
    def test_mode_before_single_layer_operation(self):
        for body in ("PEX MARKER mAsK", "PEX MARKER Film MASK", "PEX MARKER Film ANCHOR"):
            for operation in ("AND Foil", "AND Foil >= 2", "OR Foil", "XOR Foil"):
                with self.subTest(body=body, operation=operation):
                    tree, _ = self.trees(body + " " + operation + "\nPEX MAP Film Foil")
                    marker, op, mapping = tree.statements
                    self.assertEqual((marker.source_text, op.source_text, mapping.source_text),
                                     (body, operation, "PEX MAP Film Foil"))
                    self.assertEqual(marker.arguments[-1].kind, body.split()[-1].upper())

    def test_mask_command_and_intervening_map(self):
        directory = 'MaSk // wrap\r\n SVDB\n DIRECTORY "db" QUERY'
        for mode in ("", " MASK"):
            rows = ["PEX MARKER Film" + mode, directory, "PEX MAP Film Foil", "PEX MARKER film LEE"]
            for gap in (" ", "\n"):
                with self.subTest(mode=mode, gap=gap):
                    src = gap.join(rows)
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], rows)
                    self.check(src, "semantic.pex.duplicate_marker", "film")

    def test_infix_operands(self):
        for tail in ("Mask::Zone AND Foil", "Lee AND Foil", '"MASK" OR Foil'):
            with self.subTest(tail=tail):
                tree, _ = self.trees("PEX MARKER Film " + tail)
                self.assertEqual([n.source_text for n in tree.statements], ["PEX MARKER Film", tail])
