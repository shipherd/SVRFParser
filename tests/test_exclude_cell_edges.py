"""Layer operations following SPICE cell lists and MOS property pairs."""

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


CELL = "LVS SPICE EXCLUDE CELL"
MOS = "LVS MOS SWAPPABLE PROPERTIES"


class ExcludeCellEdges(CrossParserChecks):
    def assert_split(self, row, tail, gap=" ", code=None):
        with self.subTest(row=row, tail=tail, gap=gap):
            src = "LAYER G7 7\n" + row + gap + tail
            tree, _ = self.trees(src)
            self.assertEqual([s.source_text for s in tree.statements[1:]], [row, tail])
            self.check(src, code, row)

    def test_postfix_input_is_not_a_property(self):
        for gap in (" ", "\n"):
            for tail in ("G7 ANGLE > 45", "(G7) VERTEX > 3", "G7 WITH WIDTH < 2"):
                self.assert_split(MOS + " Sa7 Da7", tail, gap)
                self.assert_split(MOS + " Sa7", tail, gap, "semantic.directive.missing_argument")

    def test_postfix_input_is_not_a_cell(self):
        for tail in ("G7 ANGLE > 45", "G7 DONUT > 1", "G7 HOLES > 2", "7 AND > 1",
                     'G7 NET "n7"', "G7 COPY", "G7 SIZE BY 1"):
            self.assert_split(CELL + ' SOURCE "x7*"', tail)

    def test_complete_prefix_keeps_the_last_name(self):
        for tail in ("AND 7 > 1", "NOT ANGLE 7 < 45", "NOT WITH WIDTH 7 < 2",
                     "NOT DONUT G7", 'NET G7 "n7"', "COPY G7", "SIZE G7 BY 1"):
            self.assert_split(CELL + "S LAYOUT SOURCE u7 ANGLE::v7", tail)

    def test_net_input_after_property_pair(self):
        for tail in ('G7 NET "n7" "m7"', 'NET "G7" "n7"'):
            self.assert_split(MOS + " Sa7 Da7", tail)
        self.assert_split(CELL + " u7", '(G7) NET "n7" "m7"')

    def test_dangling_qualifier_preserves_postfix_input(self):
        bad = CELL + " LAYOUT u7::"
        for tail in ("7 AREA < 3", "7 WITH WIDTH > 1"):
            with self.subTest(tail=tail):
                src = bad + "\n" + tail
                self.check(src, "validation.parse_error", "::")
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual([s.source_text for s in tree.statements], [bad, tail])
