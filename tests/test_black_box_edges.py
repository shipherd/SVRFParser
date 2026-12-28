"""Boundaries and layer selectors for LVS box ports."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BLACK = "LVS BLACK BOX PORT"
PORT = BLACK + " 21 TagK 23"
PRESERVE = "LVS PRESERVE BOX PORTS YES"
BASE = "LAYER TagK 22\nTEXT LAYER TagK\nCONNECT 23\n"


class BlackBoxEdges(CrossParserChecks):
    def test_adjacent_operations(self):
        for row in (PORT, BLACK + " 21 TagK LVS::WireK", PRESERVE, PRESERVE + " TRANSFORM ALSO"):
            for tail in ("AND 21 23", "AND 21 > 1", "(COPY 21) AND 23", "21 AREA > 0", "21 COPY"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = BASE + "LAYER LVS::WireK 23\n" + row + gap + tail
                        tree, _ = self.trees(src)
                        self.assertEqual([s.source_text for s in tree.statements[-2:]], [row, tail])
                        self.check(src)

    def test_short_port_keeps_left_operand(self):
        row = BLACK + " 21 TagK"
        for tail in ("23 AND 21 CONNECTED", "23 AND 21 LVSCAREFUL", "(COPY 23) AND 21", "23 COPY"):
            with self.subTest(tail=tail):
                src = BASE + row + " " + tail
                self.check(src, "semantic.directive.missing_argument", row)
                tree, _ = self.trees(src)
                self.assertEqual([s.source_text for s in tree.statements[-2:]], [row, tail])

    def test_literal_layer_names(self):
        for fields in ("PinK? TagK 23", "21 LibK::PinK? 23", "21 TagK PinK?"):
            with self.subTest(fields=fields):
                self.check(BLACK + " " + fields, "validation.parse_error", "PinK?")
        src = BASE + 'LAYER "PinK?" 24\n' + BLACK + ' "PinK?" TagK 23'
        self.trees(src)
        self.check(src)

    def test_incomplete_fields_keep_next_statement(self):
        for row, site in ((BLACK + " 21 TagK::", "::"), (BLACK + " 21 TagK LibK:", ":"),
                          (PORT + " ExtraK [ LocalK = 1 ]", "ExtraK"),
                          (PRESERVE + " (LocalK = COPY 21)", "(")):
            for tail in ("NextK = COPY 21", "LAYER NextK 24"):
                with self.subTest(row=row, tail=tail):
                    src = row + " " + tail
                    self.check(src, "validation.parse_error", site)
                    tree, _ = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row)+1, len(src)))])
