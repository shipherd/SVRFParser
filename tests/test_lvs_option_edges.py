"""LVS report flags next to independent layer operations."""

from svrf_parser import parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


REPORT = "LVS REPORT OPTION"


class LvsOptionEdges(CrossParserChecks):
    def test_operation_owns_its_layer(self):
        prefix = "LAYER A 1\n"
        for tail in ("A SIZE BY 2", "(A) ANGLE == 45", "A VERTEX > 3", "A AND > 1",
                     "A NET signal", '1 NET "p" "q"', "A NET INTERACT 2 > 1", '1 WITH TEXT "q"',
                     "1 WITH NEIGHBOR > 1 SPACE < 3", "(A) RECTANGLE", "1 DONUT", "1 HOLES INNER"):
            for flags, gap in (("", " "), (" none", " "), (" E1", "\n")):
                with self.subTest(tail=tail, flags=flags):
                    row = REPORT + flags
                    src = prefix + row + gap + tail
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements[1:]], [row, tail])
                    self.check(src, None if flags else "semantic.directive.missing_argument", REPORT)

    def test_prefix_operation_leaves_flags_in_place(self):
        for tail in ("AND 1 > 2", "NOT AREA 1 > 2", "NOT ANGLE 1 == 45", "NOT WITH WIDTH 1 < 2",
                     "NOT RECTANGLE 1", "NET INTERACT 1 2 > 1", "NOT WITH NEIGHBOR 1 > 2 SPACE < 3"):
            for flags, bad in (("A av B bv C cv", ""), ("NONE", ""), ("A none", "none"), ("E10", "E10")):
                with self.subTest(tail=tail, flags=flags):
                    row = REPORT + " " + flags
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])
                    self.check(src, "semantic.directive.invalid_value" if bad else None, bad)

    def test_recovery_keeps_operation(self):
        row = REPORT + " E1,AV"
        for tail in ("1 SIZE BY 2", "1 AND > 1", "(1) ANGLE == 45"):
            with self.subTest(tail=tail):
                src = row + " " + tail
                self.check(src, "validation.parse_error", ",")
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual([s.source_text for s in tree.statements], [row, tail])
