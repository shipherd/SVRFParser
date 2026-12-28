"""Ownership of mode selectors, quoted nets and adjacent operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MODE = "PEX INDUCTANCE MODE "


class PexInductanceModeAccuracy(CrossParserChecks):
    def test_complete_prefix_does_not_take_the_last_net(self):
        for fields in ("LoOp NETS SourceNames TopLevel", "PEEC LayoutNames NETS Recursive"):
            row = MODE + fields + ' "R7" "NETS"'
            for op in ("AND 3 5", "OR 3 5", "AND 3 >= 2", "NOT INSIDE 3 5",
                       "INSIDE EDGE 3 5", "NOT RECTANGLE 3"):
                with self.subTest(fields=fields, op=op):
                    src = row + " " + op
                    tree, _ = self.trees(src)
                    self.check(src)
                    mode, operation = tree.statements
                    self.assertEqual((mode.source_text, operation.source_text), (row, op))
                    self.assertEqual([a.value for a in mode.arguments[-2:]], ["R7", "NETS"])

    def test_postfix_and_infix_inputs_stay_with_the_operation(self):
        for row in (MODE + "LOOP", MODE + 'PEEC NETS RECURSIVE "N4"'):
            for op in ("3 AREA > 2", "(3 OR 5) COPY", "3 SIZE BY 2", "3 AND > 1",
                       "3 WITH WIDTH < 2", '3 NET "P8"', "3 RECTANGLE", "3 AND 5"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, op=op, gap=gap):
                        src = row + gap + op
                        tree, _ = self.trees(src)
                        self.check(src)
                        self.assertEqual([n.source_text for n in tree.statements], [row, op])

    def test_selector_spellings_can_start_layer_operations(self):
        for fields, op in (("LOOP", "NETS AREA > 4"), ("PEEC", "LAYOUTNAMES COPY"),
                           ("LOOP", '"NETS" AND 3 5'), ('LOOP NETS "P4"', "AND 3"),
                           ('PEEC NETS "N4"', '"RECURSIVE" COPY'),
                           ('LOOP NETS "N4"', '"LOOP" AND 3')):
            row = MODE + fields
            with self.subTest(fields=fields, op=op):
                tree, _ = self.trees(row + " " + op)
                self.assertEqual([n.source_text for n in tree.statements], [row, op])

    def test_recovery_preserves_the_whole_next_statement(self):
        for fields, following, site in (
            ("LOOP NETS", "LAYOUTNAMES COPY", "LAYOUTNAMES"),
            ("PEEC NETS SOURCENAMES", "RECURSIVE AREA > 3", "RECURSIVE"),
            ("LOOP NETS TOPLEVEL", "(3 OR 4) COPY", "("),
            ("PEEC NETS (Inner = COPY 5)", "LAYER Kept 7", "("),
            ("LOOP NETS RECURSIVE TOPLEVEL", "3 WITH WIDTH > 2", "TOPLEVEL"),
        ):
            bad = MODE + fields
            for gap in (" ", "\n"):
                with self.subTest(fields=fields, following=following, gap=gap):
                    src = bad + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    failed, kept = tree.statements
                    self.assertIsInstance(failed, ast.ErrorNode)
                    self.assertEqual((failed.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        failed, kept = native["statements"]
                        self.assertEqual((failed["type"], offsets(failed)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad+gap), len(src)))
