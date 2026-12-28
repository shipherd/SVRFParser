"""HCELL options must leave independent commands and layer operations intact."""

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


EXCLUDE = "LVS EXCLUDE HCELL"
FLATTEN = "LVS FLATTEN INSIDE CELL"
SWAPPABLE = "LVS SWAPPABLE HCELL PINS"


class HcellOptionEdges(CrossParserChecks):
    def assert_split(self, row, tail):
        for gap in (" ", " // next\n"):
            with self.subTest(row=row, tail=tail, gap=gap):
                src = row + gap + tail
                tree, _ = self.trees(src)
                self.assertEqual([s.source_text for s in tree.statements], [row, tail])
                self.check(src)

    def test_swappable_is_one_choice(self):
        mapping = "HCELL UnitL UnitS"
        for option in ("GENERAL", "NONE", "TRIVIAL"):
            self.assert_split(SWAPPABLE + " " + option, mapping)
        for extra in ("(PinA PinB)", "UnitL (PinA PinB)"):
            row = SWAPPABLE + " GENERAL " + extra
            self.check(row + " " + mapping, "semantic.directive.argument_shape", row)

    def test_layout_selector_before_text(self):
        for tail in ("TEXT DEPTH ALL", "TEXT LAYER 11"):
            self.assert_split(FLATTEN + " YES LAYOUT", tail)
            bad = FLATTEN + " LAYOUT"
            src = bad + " " + tail
            self.check(src, "validation.parse_error", "TEXT")
            tree, _ = parse_with_diagnostics(src)
            self.assertEqual([s.source_text for s in tree.statements], [bad, tail])
        self.assert_split(FLATTEN + " YES", 'LAYOUT TEXT "tag" 1 2 11')

    def test_operation_boundaries(self):
        for row in (EXCLUDE + ' "Unit*"', FLATTEN + " SOURCE UnitA", FLATTEN + " YES"):
            for tail in ("NOT INSIDE 11 12", "NOT AREA 11 > 1", "AND 11 > 1",
                         "11 INSIDE EDGE 12", "11 NOT AND 12", "11 AND 12 CONNECTED",
                         "11 AREA > 1", "(11) LENGTH > 1", "11 AND > 1"):
                self.assert_split(row, tail)
        for tail in ("NOT WITH WIDTH 11 > 1", "NOT ANGLE 11 > 1", "11 WITH WIDTH > 1",
                     "11 SIZE BY 1", "11 COPY", '11 NET "netA"'):
            self.assert_split(EXCLUDE + " UnitA UnitB", tail)
