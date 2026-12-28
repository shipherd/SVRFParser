"""PEX MAP keyword names, selector boundaries and malformed fields."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class PexLayerMapEdges(CrossParserChecks):
    def test_mask_names_and_command(self):
        for gap in (" ", " // wrap\r\n"):
            row = gap.join(("PEX MAP SHORT", "Mask", "Wire(Mask)", "mAsK(PHOTONIC)"))
            tail = 'MASK SVDB DIRECTORY "Db" CCI'
            src = row + gap + tail
            self.check(src)
            mapped, kept = self.trees(src)[0].statements
            self.assertEqual((mapped.source_text, kept.source_text), (row, tail))
            _, model, _, marker, layer, flag = mapped.arguments
            self.assertEqual((model.name, marker.items[0].name, layer.name, flag.items[0].kind),
                             ("Mask", "Mask", "MASK", "PHOTONIC"))
        self.check('PEX MAP A Mask(PHOTONIC)\nPEX MAP B "mask"', "semantic.pex.map_conflict", '"mask"')

    def test_adjacent_operations(self):
        for field, tails in (
            ("Mask", ("AND X Y", "X AND COPY Y", "Mask = COPY X", "Mask { COPY X }")),
            ("Wire", ("AND X > 1", "X AND > 1", "X AREA > 1", "(X) COPY", 'X NET "N"', "(X AND Y) OR W Q")),
            ("Wire(PHOTONIC)", ("AND X Y", "(X) AND Y", "X AND Y CONNECTED", "X WITH WIDTH > 1")),
            ("Wire(Mask)", ("INSIDE EDGE X Y", "X INSIDE EDGE Y", "X SIZE BY 1")),
            ("Wire(3)", ("OR 2 3", "X AND Y LVSCAREFUL")),
        ):
            row = "PEX MAP Cal " + field
            for tail in tails:
                with self.subTest(field=field, tail=tail):
                    mapped, kept = self.trees(row + " " + tail)[0].statements
                    self.assertEqual((mapped.source_text, kept.source_text), (row, tail))
        tree, _ = self.trees("PEX MAP Cal Wire (X) COPY\nLAYER NextX 4")
        self.assertEqual([s.source_text for s in tree.statements], ["PEX MAP Cal Wire", "(X) COPY", "LAYER NextX 4"])

    def test_invalid_names_and_recovery(self):
        for suffix, site, gap in (
            ('"Open', '"Open', "\n"), ("Cal Pkg::'Open", "'Open", "\n"),
            ("Cal Wire?", "Wire?", " "), ("Cal Wire(Pkg::Tag?)", "Tag?", " "),
            ("Cal Wire::", "::", " "), ("Cal Wire(COPY X)", "COPY", " "),
        ):
            with self.subTest(suffix=suffix):
                row, tail = "PEX MAP " + suffix, "LAYER NextX 4"
                src = row + gap + tail
                self.check(src, "validation.parse_error", site)
                tree, _ = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
