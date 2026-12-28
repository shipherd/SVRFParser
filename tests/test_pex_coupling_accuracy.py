"""Numeric boundaries and error recovery for PEX coupling and solver fields."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


REFERENCE = "PEX 3DREFERENCE "
COUPLING = "PEX 3DIC COUPLING Pillar "
MODEL = "PEX NETLIST 3DIC Pillar FILE ModelA\n"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexCouplingAccuracy(CrossParserChecks):
    def test_literal_limits_before_rounding(self):
        for key, value in (("GRID_SIZE", "4.0000000000000001"),
                           ("ITERATION_LIMIT", "(+ 9007199254740992.5)"),
                           ("REGRID_LIMIT", "10000000000000001e-16"),
                           ("REGRID_MULTIPLIER", ".99999999999999999"),
                           ("REGRID_MULTIPLIER", "99999999999999999E-17")):
            with self.subTest(key=key, value=value):
                self.check(REFERENCE + key + " " + value, INVALID, value)
        self.check(REFERENCE + "GRID_SIZE 1.20e+1 ITERATION_LIMIT 2300e-2 "
                   "REGRID_LIMIT 0.00 REGRID_MULTIPLIER 100e-2")
        self.check(REFERENCE + "REGRID_MULTIPLIER 1.00000000000000001")

    def test_known_out_of_range_values(self):
        for field, value in ((REFERENCE + "GRID_SIZE ", "1e999"),
                             (REFERENCE + "REGRID_LIMIT ", "1e-999"),
                             (REFERENCE + "ITERATION_TOLERANCE ", "(1e-250 * 1e-250)"),
                             (REFERENCE + "REGRID_ABORT_FACTOR ", "1e250 * 1e250"),
                             (MODEL + COUPLING + "ANALOG MAXDISTANCE ", "1e999")):
            with self.subTest(field=field):
                self.check(field + value, INVALID, value)
        self.check(MODEL + COUPLING + "DIGITAL 1e999 MAXDISTANCE 5", INVALID, "1e999")
        self.check(REFERENCE + "GRID_SIZE (1 / 0)", "semantic.numeric.domain", "(1 / 0)")

    def test_wrapped_arithmetic(self):
        src = ("VARIABLE baseN 2\n" + MODEL + COUPLING + "DIGITAL baseN\n* 3e5 MAXDISTANCE 4\n/ 2\n"
               + REFERENCE + "GRID_SIZE baseN\n+ 1\n* 2 REGRID_LIMIT (baseN - 2)")
        self.check(src)
        tree, _ = self.trees(src)
        request, settings = tree.statements[-2:]
        self.assertEqual(request.arguments[1].arguments[0].source_text, "baseN\n* 3e5")
        self.assertEqual(settings.arguments[0].arguments[0].source_text, "baseN\n+ 1\n* 2")
        self.check(REFERENCE + "GRID_SIZE 1\n+ REGRID_LIMIT", SYNTAX, "1")

    def test_compact_dollar_name_is_not_a_statement(self):
        src = REFERENCE + "GRID_SIZE $LAYER REGRID_LIMIT 2\n+ $COPY"
        self.trees(src)
        self.check(src)

    def test_adjacent_operations(self):
        for row in (REFERENCE + "GRID_SIZE 6", COUPLING + "ANALOG MAXDISTANCE 6"):
            for following in ("AND 2 3", "4 AREA > 0", "(5) AND 7"):
                with self.subTest(row=row, following=following):
                    src = MODEL + row + " " + following
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements[-2:]], [row, following])
                    self.check(src)

    def test_recovery(self):
        for row, site in ((REFERENCE + "GRID_SIZE $", "$"),
                          (REFERENCE + "GRID_SIZE 8\n+", "8"),
                          (COUPLING + "ANALOG MAXDISTANCE 8\n* $", "8"),
                          (REFERENCE + "GRID_SIZE (3 + )\nREGRID_LIMIT\n2", ")"),
                          (COUPLING + "DIGITAL (3 *)\nMAXDISTANCE 7", ")"),
                          (REFERENCE + "GRID_SIZE 1 extra (inner = 3)\nREGRID_LIMIT 0", "extra")):
            for following in ("Keep = COPY 1", "GRID_SIZE { COPY 1 }", "LAYER Track 7"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = row + gap + following
                        self.check(src, SYNTAX, site)
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        bad, kept = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertNotIsInstance(kept, ast.ErrorNode)
                        self.assertEqual((bad.source_text, kept.source_text), (row, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row + gap), len(src)))])
