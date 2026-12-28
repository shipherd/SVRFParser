"""Capacitance operands next to independent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CAP = "PEX CAPACITANCE PARAMETERS"
GATE = "PEX GATE FRINGE SINGLE"


class PexCapBoundaryTests(CrossParserChecks):
    def test_following_operation_keeps_its_input(self):
        for row in (CAP, GATE, GATE + ' "MAXWIDTH"', CAP + ' "MAXSPACING" MAXWIDTH 2'):
            for tail in ('"MASK" COPY', "Mask::A AREA > 1", "MAXWIDTH NOT INSIDE B",
                         "MAXSPACING INSIDE EDGE B", "THICKNESS_ALIGN SIZE BY 1",
                         "A ANGLE > 1", "A AND > 1", "A NOT WITH WIDTH > 1", "A RECTANGLE"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))
                        if row in (CAP, GATE):
                            self.assertEqual(node.arguments, [])

    def test_prefix_operation_does_not_take_last_field(self):
        for row in (GATE + " MAXWIDTH MASK", GATE + ' "MASK"', CAP + " Mask MAXWIDTH 2",
                    CAP + " MAXWIDTH::A MAXSPACING 2 THICKNESS_ALIGN TOP"):
            for tail in ("AND A > 1", "NOT INSIDE A B", "NOT RECTANGLE A", "COPY A", 'MASK SVDB DIRECTORY "db"'):
                with self.subTest(row=row, tail=tail):
                    tree, _ = self.trees(row + " " + tail)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_missing_or_quoted_value_recovery(self):
        for field in ("MAXWIDTH", "MAXWIDTH 1 +", 'MAXSPACING "2"', "MAXWIDTH 1 THICKNESS_ALIGN",
                      'MAXWIDTH 1 THICKNESS_ALIGN "BOTTOM"'):
            row = CAP + " A " + field
            for tail in ("AND A B", "X NOT INSIDE B", "X SIZE BY 1", '"TOP"::X = COPY B'):
                with self.subTest(field=field, tail=tail):
                    src = row + " " + tail
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(row))))
                        self.assertEqual(offsets(right), (len(row) + 1, len(src)))

    def test_quoted_limit_component(self):
        prefix = CAP + " A MAXWIDTH "
        self.trees(prefix + 'scale::"MAXSPACING"')
        for value in ('scale::"bad', "1 + scale::'bad"):
            self.check(prefix + value, "validation.parse_error", value[-4:])
