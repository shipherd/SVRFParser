"""Multiplier names and the inputs of adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS SPICE MULTIPLIER NAME"
SETUP = "LAYER GeoX 19\r\nVARIABLE BoundX 2\r\n"


class MultiplierBoundaries(CrossParserChecks):
    def test_postfix_inputs_are_not_names(self):
        names = ('"2.5e-3"', "7ScaleX", "FactorX::03")
        row = HEAD + " " + " ".join(names)
        for tail in ("23 AREA > 2", '"GeoX" NOT AREA > BoundX', "GeoX LENGTH >= 2",
                     "(COPY 23) PERIMETER > 3", "23 VERTEX <= 4", "23 ANGLE < 30", "GeoX SIZE BY 1",
                     "23 COPY", "23 NOT RECTANGLE", "GeoX NOT DONUT", "23 HOLES EMPTY",
                     "GeoX INTERACT 24 EVEN", "GeoX INTERACT 24 ODD"):
            for gap in (" ", " // gap\r\n  "):
                with self.subTest(tail=tail, gap=gap):
                    src = SETUP + row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, op = tree.statements[2:]
                    self.assertEqual(tuple(a.source_text for a in node.arguments), names)
                    self.assertEqual((node.source_text, op.source_text), (row, tail))
                    self.assertEqual((node.end_offset, op.start_offset),
                                     (len(SETUP + row), len(SETUP + row + gap)))

    def test_complete_prefix_keeps_last_name(self):
        for tail in ("NOT AREA 23 > 2", "NOT LENGTH GeoX >= 1", "NOT RECTANGLE 23",
                     "NOT DONUT 23", "AREA > 2 23", "HOLES EMPTY 23", "SIZE 23 BY 1",
                     "COPY 23", "NOT AND 23 24", "NOT OR 23 24"):
            with self.subTest(tail=tail):
                row = HEAD + ' "09"'
                src = SETUP + row + " " + tail
                tree, _ = self.trees(src)
                self.check(src)
                node, op = tree.statements[2:]
                self.assertEqual((node.source_text, op.source_text), (row, tail))
                self.assertEqual(node.arguments[0].value, "09")

    def test_optional_selection_stops_before_next_directive(self):
        row = HEAD + " FactorX"
        for tail in ("23 HOLES > 3 EMPTY", "23 HOLES SINGULAR ALSO", "23 NOT DONUT"):
            with self.subTest(tail=tail):
                src = "\n".join((row, tail, row))
                tree, _ = self.trees(src)
                self.check(src)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail, row])

    def test_missing_name_does_not_claim_layer(self):
        for tail in ("23 AREA > 2", "GeoX NOT AREA > BoundX", "(COPY 23) SIZE BY 1"):
            with self.subTest(tail=tail):
                src = SETUP + HEAD + " " + tail
                tree, _ = self.trees(src)
                self.check(src, "semantic.directive.missing_argument", HEAD)
                self.assertEqual(tree.statements[2].arguments, [])
                self.assertEqual(tree.statements[3].source_text, tail)

    def test_recovery_keeps_postfix_input_and_error_site(self):
        for bad, site, tail in ((" 2.50e-4", "2.50e-4", "23 AREA > 2"),
                                (" -6", "-", "GeoX SIZE BY 1"),
                                (" BadX?", "BadX?", "(COPY 23) PERIMETER > 3"),
                                ("::", "::", "GeoX NOT AREA > BoundX"),
                                (", ExtraX", ",", "23 COPY")):
            with self.subTest(bad=bad):
                row = HEAD + " FactorX" + bad
                gap = " // gap\r\n  "
                src = SETUP + row + gap + tail
                self.check(src, "validation.parse_error", site)
                tree, diagnostics = parse_with_diagnostics(src)
                warning, = diagnostics
                start = src.index(site)
                self.assertEqual(warning.code, "parser.parse_error")
                self.assertEqual((warning.line, warning.col), (3, row.index(site) + 1))
                self.assertEqual((warning.start_offset, warning.end_offset), (start, start + len(site)))
                error, kept = tree.statements[2:]
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIsInstance(kept, (ast.DRCOp, ast.UnaryOp))
                self.assertEqual((kept.line, kept.col), (4, 3))
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
                expected = [("ErrorNode", (len(SETUP), len(SETUP + row))),
                            (type(kept).__name__, (len(SETUP + row + gap), len(src)))]
                self.assertEqual([(type(n).__name__, (n.start_offset, n.end_offset))
                                  for n in (error, kept)], expected)
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"][2:]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes], expected)
