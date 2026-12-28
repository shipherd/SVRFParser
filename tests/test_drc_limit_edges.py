"""Numeric inputs and statement ownership for DRC count limits."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets
from tests.test_drc_limits import CELL, DENSITY, INVALID, LABELS, MISSING, PRINT, SYNTAX


class DrcLimitEdges(CrossParserChecks):
    def test_finite_counts(self):
        cases = []
        for head in (CELL, LABELS, DENSITY, PRINT):
            for expr in ("1e600", "-1e-600", "1e250 * 1e250", "2 ^ -2048", "1 + exp(800)"):
                row = head + " " + expr
                cases.append((row, [(INVALID, "error", len(head) + 1, len(row))]))
            for expr in ("1e3", "ceil(.125)", "max(2, 3) - 1", "0e-600 + 1"):
                cases.append((head + " " + expr, []))
            cases.append(("VARIABLE Quota ENVIRONMENT\n" + head + " Quota + 1", []))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_numeric_diagnostics(self):
        for expr, reason in (("sqrt(-1)", "domain"), ("3 % 0", "domain"),
                             ("max(4)", "arity"), ("otherFn(4)", "function")):
            self.check(PRINT + " " + expr, "semantic.numeric." + reason, expr)
        self.check(CELL + " floor(.125)", INVALID, "floor(.125)")
        self.check(LABELS + " floor(.125)")
        self.check(PRINT + " (ALL)", SYNTAX, "(")

    def test_numeric_grouping(self):
        for expr in ("([7])", "max([7], 2)", "(2 + [3])"):
            with self.subTest(expr=expr):
                self.check(LABELS + " " + expr, SYNTAX, "[")

    def test_density_options_before_prefix_operation(self):
        for tail in ("AND 3 5", "OR 3 5"):
            for row, code, site in ((PRINT, MISSING, PRINT), (PRINT + " ALL", None, ""),
                                    (DENSITY + " PRINT", SYNTAX, "PRINT")):
                with self.subTest(row=row, tail=tail):
                    self.check(row + " " + tail, code, site)

    def test_nonnumeric_inputs(self):
        for head, decl, expr in ((CELL, 'VARIABLE Amount "word"', "Amount"),
                                 (LABELS, "VARIABLE Amount 3 8", "Amount + 1"),
                                 (DENSITY, "VARIABLE Amount 1e600", "Amount"),
                                 (DENSITY, "Amount = COPY 7", "Amount"),
                                 (PRINT, "LAYER Amount 41", "max(Amount, 2)")):
            with self.subTest(head=head):
                self.check(f"{decl}\n{head} {expr}", INVALID, "Amount")

    def test_conditional_inputs(self):
        prefix = '#IFDEF Variant\nVARIABLE amount "text"\n#ELSE\nVARIABLE amount '
        use = "\n#ENDIF\n" + PRINT + " Amount"
        self.check(prefix + "9 12" + use, INVALID, "Amount")
        self.check(prefix + "9" + use)
        self.check(prefix + "ENVIRONMENT" + use)
        self.check(prefix + "9" + use + "\n#IFDEF Variant\n" + LABELS + " Amount\n#ENDIF",
                   INVALID, "Amount")

    def test_qualified_scalar_before_operation(self):
        row = PRINT + " Count::Cap"
        tail = "(2 AND 7) OR 4"
        src = f"VARIABLE Count::Cap 8\n{row} {tail}"
        tree, _ = self.trees(src)
        self.check(src)
        _, directive, operation = tree.statements
        self.assertEqual((directive.source_text, operation.source_text), (row, tail))
        self.assertIn("Count::Cap", SvrfPrinter().emit(directive))

    def test_postfix_boundaries(self):
        for row, code in ((CELL, MISSING), (PRINT, MISSING), (LABELS + " 6", None), (PRINT + " ALL", None)):
            for tail in ("5 COPY", "5 AREA > 1", "5 WITH WIDTH < 2", '5 NET "tag"'):
                with self.subTest(row=row, tail=tail):
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    self.check(src, code, row)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])

    def test_malformed_operand_recovery(self):
        for bad, tail in ((CELL + " (6 + )", "LAYER Fresh 13"),
                          (LABELS + " max(2, )", "Flag = COPY 9"),
                          (PRINT + " 6 + $", "4 AND 2"),
                          (PRINT + " (2 + [3])", "LAYER Fresh 13"),
                          (DENSITY + " PRINT", "AND 3 5"),
                          (DENSITY + " ALL (4 AND 2)", "LAYER Fresh 13"),
                          (CELL + " 7 + Alias::", "Fresh = COPY 9")):
            for gap in (" ", "\n"):
                if bad.endswith("::") and gap == " ":
                    continue
                with self.subTest(bad=bad, tail=tail, gap=gap):
                    src = bad + gap + tail
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((right["type"], offsets(right)),
                                         (type(kept).__name__, (len(bad + gap), len(src))))
