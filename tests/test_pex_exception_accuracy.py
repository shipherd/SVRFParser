"""Severity ranges, scalar boundaries and recovery for PEX exceptions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX EXCEPTION SEVERITY"
SETTING = HEAD + " Check_Invalid_Values"
INVALID = "semantic.directive.invalid_value"


class PexExceptionAccuracy(CrossParserChecks):
    def test_numeric_boundaries(self):
        for key, limit in (("Check_Invalid_Values", 2), ("MultipleIdx_Ports_Warning", 1),
                           ("Multi_Layer_Pin_Netlist_Connection", 1)):
            prefix = HEAD + " " + key + " "
            for number in ("0e-999", "+10e-1", f"({limit}.000e0)"):
                with self.subTest(key=key, number=number):
                    self.check(prefix + number)
            for number in (str(limit + 1), f"({limit}.00000000000000001)", "+.99999999999999999"):
                with self.subTest(key=key, number=number):
                    self.check(prefix + number, INVALID, number)

    def test_unrepresentable_levels_are_not_unknown_variables(self):
        for number in ("1e999", "1e-999", "1e308 * 1e308", "EXP(-1000)"):
            with self.subTest(number=number):
                self.check(SETTING + " " + number, INVALID, number, strict=False)
        self.check(SETTING + " (1 / 0)", "semantic.numeric.domain", "(1 / 0)")
        self.check(SETTING + " unsetLevel", "semantic.reference.scalar_undefined", "unsetLevel")

    def test_postfix_operation_after_severity(self):
        body = SETTING + " 1"
        for tail in ("Band AREA > 2", "(Band) LENGTH > 2", "Band WITH WIDTH > 2",
                     "Band COPY", 'Band NET "keep"'):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    src = "LAYER Band 5\n" + body + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    _, setting, operation = tree.statements
                    self.assertEqual((setting.source_text, operation.source_text), (body, tail))

    def test_missing_fields_do_not_claim_postfix_inputs(self):
        for bad, tail in (("PEX EXCEPTION", "Severity AREA > 2"), (HEAD, "Band PERIMETER > 2"),
                          (SETTING, "Band WITH WIDTH > 2"), (SETTING + " 1 extra", "(Band) COPY")):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, tail=tail, gap=gap):
                    self.assert_recovery(bad, gap, tail)

    def test_balanced_invalid_fields_recover_as_one(self):
        for expr in ("MAX(,2)", "(1 + )", "MAX(1,\n)", "(COPY Band)", "MIN(1, Band OR Rim)",
                     "1 extra (Inner = COPY Band)"):
            for gap in (" ", "\n"):
                with self.subTest(expr=expr, gap=gap):
                    self.assert_recovery(SETTING + " " + expr, gap, "LAYER Kept 17")
        self.assert_recovery(SETTING + " (0, 1)", " ", HEAD + " Xcell_Not_Found +1")
        self.assert_recovery(SETTING + " MAX(1,)", " ", "Band AND Rim")

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertNotIsInstance(kept, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(bad))), (type(kept).__name__, (len(bad + gap), len(src)))])
