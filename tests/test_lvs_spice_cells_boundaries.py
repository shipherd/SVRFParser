"""Wrapped exclusion and property names at statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "LVS SPICE EXCLUDE CELL"
MOS = "LVS MOS SWAPPABLE PROPERTIES"
LAYERS = "LAYER X1 1\nLAYER Y1 2\n"


class SpiceCellBoundaries(CrossParserChecks):
    def test_wrapped_selector_components(self):
        for command in (CELL, CELL + "S LAYOUT SOURCE", MOS):
            with self.subTest(command=command):
                row = command + ' "Bank":: // wrap\r\nSource\nPin :\nLAYOUT'
                src = row + "\nSOURCE PRIMARY Top1"
                self.check(src)
                tree, _ = self.trees(src)
                directive, following = tree.statements
                self.assertEqual((directive.source_text, following.source_text), (row, "SOURCE PRIMARY Top1"))
                left, right = directive.arguments[-2:]
                self.assertEqual((left.name, right.name), ('"Bank"::Source', "Pin:LAYOUT"))

    def test_last_name_before_prefix(self):
        for row in (CELL + ' LAYOUT Lib::\n"AND"', MOS + ' "LAYOUT"\nPin::\n"SOURCE"'):
            for tail in ("AND X1 Y1", 'NOT INSIDE X1\n"Y1"', "AND X1 LAYOUT::Y1",
                         "DONUT X1", "HOLES Y1 EMPTY"):
                with self.subTest(row=row, tail=tail):
                    src = LAYERS + row + " " + tail
                    self.check(src)
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements[2:]], [row, tail])

    def test_next_infix_line_is_not_a_wrapped_operand(self):
        row = CELL + ' "AND"'
        first, second = "X1 NOT INSIDE Y1", "X1 AND Y1"
        src = LAYERS + row + " " + first + "\n" + second
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements[2:]], [row, first, second])

    def test_postfix_without_comparison(self):
        for row in (CELL + 'S SOURCE "LAYOUT"\n"AND"', MOS + ' "SOURCE" "LAYOUT"'):
            for tail in ("X1 DONUT", '"X1" HOLES', "X1 HOLES INNER", "(X1) HOLES EMPTY"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = LAYERS + row + gap + tail
                        self.check(src)
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements[2:]], [row, tail])

    def test_wrapped_error_recovery(self):
        for bad, site in ((CELL + ' A1,\n"LAYOUT"\nSource::"AND"', ","),
                          (CELL + 'S SOURCE LAYOUT\n"AND"\nB1', "LAYOUT"),
                          (MOS + ' P1 Q1 Extra1\n"AND"', "Extra1"),
                          (CELL + " Broken1::", "::")):
            for tail in ('"Next1" { COPY 1 }', "SOURCE PRIMARY Top1", "7 HOLES EMPTY"):
                with self.subTest(bad=bad, tail=tail):
                    src = bad + "\n" + tail
                    self.check(src, "validation.parse_error", site)
                    tree, warnings = parse_with_diagnostics(src)
                    self.assertEqual(len(warnings), 1)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        first, second = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((first["type"], offsets(first)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(second), (len(bad) + 1, len(src)))
