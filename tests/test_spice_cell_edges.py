"""Statement ownership and literal names for SPICE exclusions and MOS pairs."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "LVS SPICE EXCLUDE CELL"
CELLS = CELL + "S"
MOS = "LVS MOS SWAPPABLE PROPERTIES"
DUPLICATE = "semantic.lvs_property.duplicate_pair"
SYNTAX = "validation.parse_error"


class SpiceCellEdges(CrossParserChecks):
    def test_following_operations(self):
        layers = "LAYER aa7 1\nLAYER bb7 2\n"
        for row in (CELL + ' SOURCE "q**7*"', CELLS + " q7 qr::s7", MOS + " pj7 pk7"):
            for tail in ("AND aa7 bb7", "NOT INSIDE aa7 bb7", "aa7 NOT AND bb7",
                         "(aa7) NOT AND bb7", "aa7 AND COPY bb7", "aa7 AND bb7",
                         "aa7 AREA > 3", "(aa7) PERIMETER > 1", "NOT AREA aa7 > 3"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = layers + row + gap + tail
                        tree, _ = self.trees(src)
                        self.assertEqual([s.source_text for s in tree.statements[2:]], [row, tail])
                        self.check(src)

    def test_line_terminated_components(self):
        for row in (CELL + ' h7::"k7*\nb7', MOS + " h7::'k7\nb7"):
            with self.subTest(row=row):
                tree, _ = self.trees(row)
                node, = tree.statements
                self.assertEqual(len(node.arguments), 2)
                self.check(row)

    def test_qualified_property_pairs(self):
        first = MOS + ' "pq7"::r7 s7:"t7"'
        second = MOS + ' PQ7::R7 "S7:T7"'
        src = first + "\n" + second
        tree, _ = self.trees(src)
        self.assertEqual([a.name for a in tree.statements[0].arguments], ['"pq7"::r7', 's7:"t7"'])
        self.check(first)
        self.check(src, DUPLICATE, second)
        self.check("#IFDEF g7\n" + first + "\n#ENDIF\n" + second,
                   DUPLICATE, second, strict=False, severity="warning")
        self.check("#IFDEF g7\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        self.check(first + "\n" + MOS + " PQ7::R7 S7:T70")

    def test_exclusions_are_additive(self):
        names = '"*" "*q7**" "Q?7" "q7" "q7" Source7 Layout7'
        rows = [CELL + " LAYOUT " + names, CELLS + " LAYOUT SOURCE " + names]
        src = "\n".join(rows)
        self.check(src)
        tree, _ = self.trees(src)
        for row, node in zip(rows, tree.statements, strict=True):
            self.assertEqual(node.source_text, row)
            self.assertEqual([arg.source_text for arg in node.arguments[-7:]], names.split())

    def test_reserved_symbols_in_bare_names(self):
        for row, site in ((CELL + " q7?x7", "q7?"), (CELLS + " q7::x7?", "x7?"),
                          (MOS + " pq7? r7", "pq7?"), (CELL + " q7::r7*", "*")):
            with self.subTest(row=row):
                self.check(row, SYNTAX, site)

    def test_missing_cell_before_command(self):
        for tail, site in (("TEXT DEPTH 7", "TEXT"), ("TEXT LAYER 7", "TEXT")):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    bad = CELL + " LAYOUT"
                    src = bad + gap + tail
                    self.check(src, SYNTAX, site)
                    tree, _ = parse_with_diagnostics(src)
                    self.assertEqual([s.source_text for s in tree.statements], [bad, tail])

    def test_bad_tail_recovery(self):
        for bad, site in ((CELL + " SOURCE q7::", "::"), (CELLS + " q7 r7:z7:", ":"),
                          (MOS + " pq7 r7::", "::"), (MOS + " pq7 r7 [ w7 = 2 ]", "[")):
            for tail in ("v7 = COPY 1", "v7 { COPY 1 }", "LAYER v7 2", "SOURCE PRIMARY v7"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, tail=tail, gap=gap):
                        src = bad + gap + tail
                        self.check(src, SYNTAX, site)
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual(len(diagnostics), 1)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(b), (len(bad + gap), len(src)))
