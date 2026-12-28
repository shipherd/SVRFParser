"""Statement boundaries for LVS connection selectors."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.test_lvs_select_connects import HEADS


class SelectConnectsEdgeTests(CrossParserChecks):
    def test_adjacent_operations(self):
        for head in HEADS:
            for mode in ("ALL", "BY\nLAYER TrackQ", "BY [A1 A2 BY CutQ] [A2 A3]"):
                row = head + " " + mode
                for tail in ("AND 3 4", "5 AREA > 1", "WireQ WITH WIDTH < 2", '6 NET "TapQ"', "7 COPY"):
                    with self.subTest(row=row, tail=tail):
                        tree, _ = self.trees(row + " " + tail)
                        self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_bad_selectors_keep_operation(self):
        for suffix, site, tail in (("BY LAYER", "COPY", "COPY 1"),
                                   ("ALL BY [A1 A2]", "BY", "3 AREA > 1"),
                                   ("BY LAYER A1 BY [A2 A3]", "BY", "4 WITH WIDTH < 2")):
            with self.subTest(suffix=suffix):
                row = HEADS[0] + " " + suffix
                src = row + "\n" + tail
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_dangling_by_before_layer_statement(self):
        for head in HEADS:
            row = head + " BY"
            for tail in ("LAYER TrackQ 31", "LAYER\nDieQ::TrackQ\n32",
                         "LAYER MAP >= 7 DATATYPE 0 33", "LAYER RESOLUTION TrackQ 4"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        src = row + gap + tail
                        self.check(src, "validation.parse_error", "LAYER")
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
