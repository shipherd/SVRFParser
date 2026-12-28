"""Selector boundaries shared by the two DRC ordering directives."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEADS = ("DRC PRIORITIZE CHECK", "DRC TERMINATE EXECUTIVE CHECK")


class DrcOrderEdges(CrossParserChecks):
    def test_qualified_patterns(self):
        for head in HEADS:
            for spelling, value in (
                ("eMpTy :: ?LeafQ", "eMpTy::?LeafQ"),
                ("EMPTY /* gap */ : *AND", "EMPTY:*AND"),
                ('?RootQ :: "Part Q"', "?RootQ::Part Q"),
                ("NsQ::Mid*Q : 007 :: ?OR", "NsQ::Mid*Q:007::?OR"),
                ("EMPTY // wrap\r\n::UnitQ", "EMPTY::UnitQ"),
                ('AliasQ::\n"Layer Q"', "AliasQ::Layer Q"),
                ("LAYER :: COPY", "LAYER::COPY"),
                ("SetQ :: AND-?LeafQ", "SetQ::AND-?LeafQ"),
            ):
                with self.subTest(head=head, spelling=spelling):
                    row = head + " " + spelling
                    tree, _ = self.trees(row)
                    node, = tree.statements
                    arg, = node.arguments
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual((arg.value, arg.source_text), (value, spelling))
                    self.check(row)

    def test_compact_operators_and_adjacent_statements(self):
        for head in HEADS:
            for pattern, tail in (
                ("AND-?LeafQ", "LAYER TrackQ 23"),
                ("OR+*MarkQ", "SlotQ::WireQ = COPY 23"),
                ("NOT-?KeyQ", "NameQ { COPY 23 }"),
                ("AND?LeafQ", "AND 23 24"),
                ("?OR", "23 AND 24"),
                ("KeepQ", "23 INSIDE EDGE 24"),
                ("KeepQ", "INSIDE EDGE 23 24"),
                ("KeepQ", "23 NOT INSIDE 24"),
                ("KeepQ", "EMPTY :: InputQ AND 24"),
                ("KeepQ", "EMPTY :: InputQ = COPY 24"),
                ("KeepQ", "EMPTY :: InputQ { COPY 24 }"),
                ("KeepQ", "NOT INSIDE 23 24"),
                ("KeepQ", "23 AND COPY 24"),
                ("KeepQ", "23 AND(24 OR 25)"),
                ("KeepQ", "AND 23 > 1"),
                ("KeepQ", "23 AND > 1"),
                ("KeepQ", "23 AREA > 4"),
                ("KeepQ", "(23) ANGLE >= 45"),
                ("KeepQ", "NOT AREA 23 > 4"),
                ("KeepQ", "23 SIZE BY 2"),
                ("KeepQ", "23 WITH WIDTH > 1"),
                ("KeepQ", "23 COPY"),
            ):
                for gap in (" ", " // split\r\n"):
                    with self.subTest(head=head, pattern=pattern, tail=tail, gap=gap):
                        row = head + " RootQ " + pattern
                        tree, _ = self.trees(row + gap + tail)
                        order, kept = tree.statements
                        self.assertEqual([arg.value for arg in order.arguments], ["RootQ", pattern])
                        self.assertEqual((order.source_text, kept.source_text), (row, tail))
                        self.assertEqual((order.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_dangling_pattern_qualifier(self):
        for head in HEADS:
            for suffix, gap, tail in (
                ("RootQ*PartQ::", " ", "LAYER TrackQ 23"),
                ("RootQ*PartQ ::", " ", "WireQ = COPY 23"),
                ("RootQ ::", " ", "LAYER TrackQ 23"),
                ("RootQ ::", " ", "AND 23 24"),
                ("RootQ::", "\n", "FlagQ { COPY 23 }"),
            ):
                with self.subTest(head=head, suffix=suffix, tail=tail):
                    row = head + " " + suffix
                    src = row + gap + tail
                    self.check(src, "validation.parse_error", "::")
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, tail))
