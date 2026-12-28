"""Statement ownership after legacy PEX NETLIST options."""

from tests.parser_checks import CrossParserChecks


class PexNetlistBoundaries(CrossParserChecks):
    def split_request(self, request, gap, following):
        src = request + gap + following
        tree, _ = self.trees(src)
        self.check(src)
        output, kept = tree.statements
        self.assertEqual((output.source_text, kept.source_text), (request, following))
        self.assertEqual((output.end_offset, kept.start_offset), (len(request), len(request + gap)))
        return output.arguments[-1]

    def test_layout_before_text_commands(self):
        for model in ("LUMPED", "DISTRIBUTED"):
            request = f"PEX NETLIST {model} Out HSPICE Layout"
            for gap in (" ", " // next\r\n"):
                for tail in ("TEXT DEPTH ALL", "TEXT LAYER 7", "TEXT PRINT USER", "TEXT\nPRINT MAXIMUM 5"):
                    with self.subTest(model=model, gap=gap, tail=tail):
                        mode = self.split_request(request, gap, tail)
                        self.assertEqual((mode.kind, mode.arguments), ("LAYOUT", []))

    def test_mask_value_before_directory_operand(self):
        request = "PEX NETLIST LUMPED Out HSPICE SOURCE MASK Svdb"
        for gap in (" ", "\n"):
            for tail in ("DIRECTORY = COPY 1", "Directory::Net AND 2", "Directory:Net { COPY 3 }"):
                with self.subTest(gap=gap, tail=tail):
                    mask = self.split_request(request, gap, tail)
                    value, = mask.arguments
                    self.assertEqual((mask.kind, value.name, value.end_offset), ("MASK", "Svdb", len(request)))

    def test_independent_commands_and_qualified_operands(self):
        for last, tail in (
            ("SOURCE", "LAYOUT TEXT Layer 1 2 3"),
            ("LAYOUT", 'MASK SVDB DIRECTORY "Db"'),
            ("SOURCE MASK", "LAYOUT PATH Length.Net"),
            ("LAYOUT MASK", 'SOURCE PATH "Input"'),
            ("SOURCE MASK", "LAYER Wire 7"),
            ("LAYOUT MASK", "Layer::Wire AND 2"),
            ("SOURCE", "Path::Wire = COPY 2"),
        ):
            with self.subTest(last=last, tail=tail):
                request = "PEX NETLIST DISTRIBUTED Out HSPICE " + last
                option = self.split_request(request, " ", tail)
                self.assertEqual((option.kind, option.arguments), (last.split()[-1], []))
