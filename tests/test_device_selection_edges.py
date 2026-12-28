"""Device and seed names that border independent commands."""

from tests.parser_checks import CrossParserChecks


ERC = ("LVS ERC SELECT DEVICE", "LVS RECON ERC SELECT DEVICE")
SEEDS = ("LVS SELECT DEVICE BY SEED LAYER", "LVS UNSELECT DEVICE BY SEED LAYER")


class LvsDeviceSelectionBoundaryTests(CrossParserChecks):
    def test_command_aliases_as_names(self):
        for head in ERC:
            with self.subTest(head=head):
                src = head + " mOs dEv(\npErim) PeRiM(Dev) rEs"
                tree, _ = self.trees(src)
                node, = tree.statements
                mos, first, second, res = node.arguments
                self.assertEqual((mos.kind, res.kind), ("MOS", "RES"))
                self.assertEqual((first.component_type.name, first.component_subtype.name), ("dEv", "pErim"))
                self.assertEqual((second.component_type.name, second.component_subtype.name), ("PeRiM", "Dev"))
                self.check(src)
        for head in SEEDS:
            with self.subTest(head=head):
                src = "LAYER Perim 3\nLAYER Dev 4\n" + head + "\npErim dEv AND 7 8"
                tree, _ = self.trees(src)
                selection, operation = tree.statements[-2:]
                self.assertEqual([a.name for a in selection.arguments], ["PERIM", "DEV"])
                self.assertEqual(operation.source_text, "AND 7 8")
                self.check(src)

    def test_last_selector_before_operation(self):
        for head in ERC + SEEDS:
            row = head + (" MOS RES" if head in ERC else " SeedA")
            for tail in ("AND 7 8", "NOT INSIDE 7 8", "NOT AREA 7 > 1", "7 AREA > 1",
                         "7 COPY", "7 AND 8", "PERIM 7 > 1", "DEV Q SeedA LeadA(p)"):
                for gap in (" ", " // next\r\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        src = "LAYER SeedA 3\nLAYER LeadA 4\n" + row + gap + tail
                        tree, _ = self.trees(src)
                        selection, following = tree.statements[2:]
                        self.assertEqual((selection.source_text, following.source_text), (row, tail))
                        self.check(src)
