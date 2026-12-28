"""Constrained netlist settings and source-ordered wrap counts."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


UNIT = "PEX NETLIST CAPACITANCE UNIT"
WRAP = "PEX NETLIST LINEWRAP"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"


class PexNetlistLimitsAccuracyTests(CrossParserChecks):
    def test_count_inputs(self):
        use = WRAP + " MAX(80, CEIL(cols))"
        for declaration in (
            'VARIABLE Cols "96"', "VARIABLE Cols 96 104", "LAYER Cols 12", "Cols = COPY 3",
            "VARIABLE Cols 1e500", "VARIABLE Cols +1e-500", "VARIABLE Cols 1e200 * 1e200",
            "VARIABLE Cols EXP(1000)", "VARIABLE Cols 1e-250 / 1e250",
        ):
            with self.subTest(declaration=declaration):
                src = declaration + "\n" + use
                self.check(src, INVALID, "cols")
                self.check(src, INVALID, "cols", strict=False)
        for value in ("ENVIRONMENT", "37.5", "40 + 40", "1e200"):
            self.check(f"VARIABLE Cols {value}\n{use}")
        self.check(use + "\nVARIABLE Cols 1e500", "semantic.variable.before_definition", "cols")

    def test_conditional_count_inputs(self):
        first = "#IFDEF Mode\nVARIABLE No::Cols 1e500\n#ELSE\nVARIABLE No::Cols "
        use = "\n#ENDIF\n" + WRAP + " (no::cols + 1)"
        self.check(first + "88 91" + use, INVALID, "no::cols")
        for other in ("90", "ENVIRONMENT"):
            self.check(first + other + use)
        self.check("VARIABLE Cols 92\n" + WRAP + " Cols * 1e308", INVALID, "Cols * 1e308")

    def test_finite_count_expressions(self):
        for field in ("MAX(80, 1e-500)", "2 ^ 1024", "80 + 1e-250 * 1e-250", "1e200 * 1e200"):
            with self.subTest(field=field):
                self.check(f"{WRAP} {field}", INVALID, field)
        src = f"VARIABLE Widths 40.25\n{WRAP} FLOOR(Widths * 2)"
        self.trees(src)
        self.check(src)
        self.check(f"{WRAP} 80 / (2 - 2)", "semantic.numeric.domain", "80 / (2 - 2)")

    def test_following_postfix_operation(self):
        for tail in ("7 ANGLE < 23", "(4 OR 6) SIZE BY 2"):
            for head, field in ((WRAP, " NO"), (WRAP, " (40 + 41)"), (UNIT, " +1e-12")):
                for suffix in ("", field):
                    with self.subTest(head=head, suffix=suffix, tail=tail):
                        row = head + suffix
                        src = row + " // next\r\n" + tail
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                        self.check(src, None if suffix else MISSING, row)
        self.check(f"{WRAP} 82 ANGLE 7 < 23")
        self.check(f"{UNIT} 1e-12 SIZE 7 BY 2")

    def test_malformed_limit_recovery(self):
        for row, site, tail in (
            (UNIT + " (1e-12)", "(", "Keep = COPY 2"),
            (UNIT + " 1e-12 * 1", "*", "5 AREA > 2"),
            (UNIT + " +", "+", "3 SIZE BY 2"),
            (UNIT + " wrong", "wrong", "7 ANGLE < 3"),
            (WRAP + " >= 90", ">=", "Keep = COPY 2"),
            (WRAP + " 80 < 90", "<", "5 AREA > 2"),
            (WRAP + " 87 +", "87", "3 WITH WIDTH < 2"),
            (WRAP + " 87 +", "87", "7 ANGLE < 3"),
            (WRAP + " NO 92", "92", "(4 OR 6) SIZE BY 2"),
            (WRAP + " (80 + [2])", "[", "7 ANGLE > 5"),
            (WRAP + " MAX([81], 80)", "[", "Keep = COPY 3"),
        ):
            for gap in (" ", "\r\n"):
                with self.subTest(row=row, gap=gap, tail=tail):
                    src = row + gap + tail
                    self.check(src, "validation.parse_error", site)
                    tree, _ = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes], [
                            ("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src))),
                        ])
