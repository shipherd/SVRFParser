"""An arithmetic operand cannot consume the next layer assignment."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


SYNTAX = "validation.parse_error"


class AssignmentOperandTests(CrossParserChecks):
    def test_sign_before_assignment_list(self):
        for sign in ("+", "-"):
            for gap in ("", " ", " /* gap */ "):
                with self.subTest(sign=sign, gap=gap):
                    self.check(sign + gap + "GainQ=1.5 OffsetQ=3", SYNTAX, "GainQ")

    def test_incomplete_arithmetic_before_assignment(self):
        for op in ("+", "-", "*", "/", "^", "%", "&&", "||"):
            with self.subTest(op=op):
                self.check(f"SumQ = (1 + 2) {op} NextQ = COPY 3", SYNTAX, "NextQ")
        self.check("VARIABLE TermQ 2\nSumQ = 1 + TermQ = 3", SYNTAX, "TermQ")
        self.check("SumQ = 1 + LibQ::TailQ = 3", SYNTAX, "LibQ")
        self.check("SumQ = 1 + TailQ\n= 3", SYNTAX, "TailQ")
        self.check("SumQ = 1 +\nTailQ = 3", SYNTAX, "\n")

    def test_recovery_keeps_both_assignments(self):
        first, second = "FirstQ = COPY 1", "SecondQ = COPY 2"
        for bad in ("+", "SumQ = (1 + 2) +"):
            with self.subTest(bad=bad):
                src = f"{bad} {first} {second}"
                tree, issues = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in issues], ["parser.parse_error"])
                error, left, right = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIsInstance(left, ast.LayerAssignment)
                self.assertIsInstance(right, ast.LayerAssignment)
                self.assertEqual((error.source_text, left.source_text, right.source_text), (bad, first, second))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(tree.to_dict(False), json.loads(self.native(src, "--ast")))

    def test_complete_expressions_keep_following_assignment(self):
        for body in ("OutQ = 1 + StepQ", "OutQ = SIZE 1 BY +StepQ",
                     "OutQ = AREA 1 == StepQ", "PEX REDUCE CC RATIO StepQ + StepQ",
                     "OutQ = DFM PROPERTY 1 [+ScratchQ = AREA()]"):
            with self.subTest(body=body):
                src = f"VARIABLE StepQ .25\n{body} NextQ = COPY 2"
                self.check(src)
                tree, _ = self.trees(src)
                _, actual, kept = tree.statements
                self.assertEqual((actual.source_text, kept.source_text), (body, "NextQ = COPY 2"))

    def test_generic_equals_in_groups_and_assignment_rhs(self):
        for expr in ("FieldQ = 3", "[FieldQ = 3]", "[1 + FieldQ = 3]", "(1 + FieldQ = 3)"):
            with self.subTest(expr=expr):
                tree, _ = self.trees("OutQ = " + expr)
                statement, = tree.statements
                self.assertIsInstance(statement.expression, ast.BinaryOp)
                self.assertEqual(statement.expression.op, "=")

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_non_deck_netlist_continuations_and_equations(self):
        blocks = {"PEX NETLIST MOSFET PROPERTY": (1, 3), "PEX REDUCE CC": (2,)}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=blocks))
        for title, indices in blocks.items():
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index - 1]
                    assignment = re.search(r"\+[ \t]*(\w+)[ \t]*=(?!=)", src)
                    self.assertIsNotNone(assignment)
                    self.check_diagnostics(src, [(SYNTAX, "error", *assignment.span(1))])
