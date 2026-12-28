"""Cell names, flattening controls and following layer expressions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


EXCLUDE = "LVS EXCLUDE HCELL "
FLATTEN = "LVS FLATTEN INSIDE CELL "
LAYER = "LAYER Wire7 7\n"


class LvsHcellsBoundaries(CrossParserChecks):
    def test_wrapped_qualified_names(self):
        rows = "HCELL No::Tile7 Ref7\nHCELL No::Tile7 Ref8\nHCELL Other7 Ref7\n"
        self.check(rows, "semantic.hcell.many_to_many", "HCELL Other7 Ref7")
        for prefix in (EXCLUDE, FLATTEN, FLATTEN + "LAYOUT SOURCE "):
            for gap in (" ", " // wrap\r\n"):
                with self.subTest(prefix=prefix, gap=gap):
                    name = "No::" + gap + "Tile7"
                    src = (rows if prefix == EXCLUDE else "") + prefix + name
                    self.check(src)
                    tree, _ = self.trees(src)
                    cell = tree.statements[-1].arguments[-1]
                    self.assertIsInstance(cell, ast.TraceName)
                    self.assertEqual((cell.name, cell.source_text), ("No::Tile7", name))

    def test_following_operations(self):
        for row in (EXCLUDE + 'Tile7 "Row?7"', FLATTEN + 'SOURCE Lib7::"Row?"',
                    FLATTEN + "YES LAYOUT", FLATTEN + "NO"):
            for tail in ("7 HOLES", "(7) HOLES EMPTY", "Wire7 DONUT", "Wire7 WITH LENGTH > 2",
                         "7 ANGLE > 15", "NOT DONUT 7", "HOLES 7 EMPTY", "DONUT Wire7",
                         '7 NET "n7" "n8"', '(7) NOT NET "n7" "n8"'):
                self.assert_split(row, tail)

    def test_net_after_control_or_name(self):
        for op in ("NET", "NOT NET"):
            for row in (FLATTEN + "YES", FLATTEN + "LAYOUT SOURCE YES", FLATTEN + "NO"):
                self.assert_split(row, f'Wire7 {op} "n7" "n8"')
            self.assert_split(EXCLUDE + "Tile7", f'{op} Wire7 "n7" "n8"')

    def assert_split(self, row, tail):
        for gap in (" ", " // next\n"):
            with self.subTest(row=row, tail=tail, gap=gap):
                src = LAYER + row + gap + tail
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements[1:]], [row, tail])
                self.check(src)

    def test_invalid_fields_keep_next_statement(self):
        for bad, site, tail in (
            (EXCLUDE + "Tile7?Part7", "Tile7?", "HCELL Unit7 Ref7"),
            (FLATTEN + "SOURCE Lib7::Tile7?", "Tile7?", "LAYER Next7 8"),
            (EXCLUDE + "Yes::", "::", "7 DONUT"),
            (FLATTEN + "Layout::", "::", '7 NET "n7" "n8"'),
            (FLATTEN + "NO YES", "YES", "(7) HOLES EMPTY"),
            (FLATTEN + "YES NO", "NO", 'Wire7 NET "n7" "n8"'),
        ):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, tail=tail, gap=gap):
                    src = LAYER + bad + gap + tail
                    self.check(src, "validation.parse_error", site)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual(len(ds), 1)
                    error, kept = tree.statements[1:]
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes[1:]], [
                            ("ErrorNode", (len(LAYER), len(LAYER + bad))),
                            (type(kept).__name__, (len(LAYER + bad + gap), len(src))),
                        ])
