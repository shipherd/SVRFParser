"""PEX netlist pair spelling, exact layer IDs and adjacent statements."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


GLOBAL = "PEX NETLIST GLOBAL NETS"
GROUND = "PEX NETLIST GROUNDLAYER"
MOSFET = "PEX NETLIST MOSFET PROPERTY"
VIA = "PEX NETLIST VIA DEVICE"


class PexNetlistPairsAccuracy(CrossParserChecks):
    def test_exact_layer_ids_before_mapping(self):
        for head in (GROUND, VIA):
            self.check(head + " 0.0e-500 LowZ + /* sign */ .70e1 MidZ 10485750e-1 HighZ 7 MidZ")
            for raw, rounded in (("1e-400", "0"), ("-1e-400", "0"),
                                 ("7.00000000000000001", "7"),
                                 ("+ /* sign */ 6999999999999999999e-18", "7"),
                                 ("1048575.000000000001", "1048575")):
                with self.subTest(head=head, raw=raw):
                    # An invalid layer must not conflict with the real integer mapping.
                    src = f"{head} {raw} FirstZ {rounded} SecondZ"
                    self.check(src, "semantic.pex.layer_number", raw)

    def test_qualified_net_numbers_are_literal(self):
        name = '007 // wrap\r\n::"PinZ":04'
        for row, other in ((GLOBAL, 'PEX EXTRACT EXCLUDE 007::pinz:04'),
                           (GROUND + " 7", GROUND + ' 07 "007::pinz:04"')):
            with self.subTest(row=row):
                src = row + " " + name + "\n" + other
                node, _ = self.trees(src)[0].statements
                net = node.arguments[-1]
                self.assertIsInstance(net, ast.TraceName)
                self.assertEqual((net.name, net.source_text), ('007::"PinZ":04', name))
                self.check(src)
        self.check(GLOBAL + " 007::PinZ\nPEX EXTRACT EXCLUDE 7::PinZ",
                   "semantic.pex.global_exclude", "007::PinZ")
        self.check(GROUND + " 7 007::PinZ + 7 7::PinZ", "semantic.pex.netlist_map_conflict", "+ 7")

    def test_operation_ownership(self):
        for row in (GLOBAL + " 007", GROUND + " 12 Mask", MOSFET + " DrainZ SourceZ",
                    VIA + ' Layer // split\n::ViaZ Copy // split\n::ModelZ'):
            for tail in ("7 AREA > 1", "7 AND > 1", "(7) COPY", "7 SIZE BY 1", "7 WITH WIDTH < 3",
                         '7 NET "PinZ"', "7 AND 2 CONNECTED", "7 INSIDE EDGE 2",
                         "AND 1 > 2", "AND 1 LAYER::Y", "NOT INSIDE 1 2", "INSIDE EDGE 1 2"):
                with self.subTest(row=row, tail=tail):
                    node, kept = self.trees(row + " " + tail)[0].statements
                    self.assertEqual((node.source_text, kept.source_text), (row, tail))

    def test_incomplete_pairs_stop_before_postfix(self):
        tail = "7 AREA > 1"
        for row in (VIA + " 12", GROUND + " TopZ"):
            self.check(row + " " + tail, "semantic.directive.argument_shape", row)
        self.check(GLOBAL + " " + tail, "semantic.directive.missing_argument", GLOBAL)
        self.check(MOSFET + " DrainZ " + tail, "semantic.directive.argument_shape", "DrainZ",
                   strict=False, severity="warning")

    def test_bad_field_keeps_postfix_operand(self):
        for row, site, tail in (
            (VIA + " +", "+", "7 COPY"),
            (GROUND + " 4 007::", "::", "7 AREA > 1"),
            (MOSFET + " DrainZ Bad?", "Bad?", "(7) COPY"),
            (GLOBAL + " Bad::", "::", "7 WITH WIDTH < 3"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(row=row, gap=gap):
                    src = row + gap + tail
                    self.check(src, "validation.parse_error", site)
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual(len(errors), 1)
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes], [
                            ("ErrorNode", (0, len(row))),
                            (type(kept).__name__, (len(row)+len(gap), len(src))),
                        ])
