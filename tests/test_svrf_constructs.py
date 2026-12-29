"""Tests for shared SVRF construct classification."""

from __future__ import annotations

import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.svrf_constructs import count_svrf_constructs, is_svrf_construct


class SvrfConstructTests(unittest.TestCase):
    def test_counts_macro_calls_as_svrf_constructs(self):
        tree = parse("CMACRO WIDTH_CHECK poly 0.5\n")

        self.assertEqual(1, count_svrf_constructs(tree.statements))
        self.assertTrue(is_svrf_construct(tree.statements[0]))

    def test_ifdef_subclasses_count_as_deck_statements(self):
        for cls in (ast.IfDef, ast.IfDefExp, ast.GridDirectionChoice, ast.DfmFormulaChoice):
            with self.subTest(node=cls.__name__):
                self.assertTrue(is_svrf_construct(cls(name="ENABLE")))

    def test_fields_and_expressions_are_not_deck_statements(self):
        for node in (ast.ReportWarningLimit(), ast.PercGroup(), ast.PropertyBlock(),
                     ast.IfExpr(), ast.DRCOp(), ast.ErrorNode("bad", "???")):
            with self.subTest(node=type(node).__name__):
                self.assertFalse(is_svrf_construct(node))

    def test_tvf_counts_once_only_when_its_body_contains_svrf(self):
        empty = ast.TvfScript()
        fields = ast.TvfScript(body=[ast.ReportWarningLimit()])
        deck = ast.TvfScript(body=[ast.TvfScript(body=[ast.Define(), ast.LayerDef()])])
        self.assertFalse(is_svrf_construct(empty))
        self.assertFalse(is_svrf_construct(fields))
        self.assertEqual(1, count_svrf_constructs([empty, fields, deck]))

    def test_macro_only_input_is_not_labeled_as_no_svrf_constructs(self):
        result = validate_svrf("CMACRO NO_SUCH_MACRO ARG1\n")

        self.assertFalse(result.valid)
        self.assertIn("semantic.macro.undefined", {diag.code for diag in result.errors})
        self.assertNotIn("validation.no_svrf_constructs", {diag.code for diag in result.errors})


if __name__ == "__main__":
    unittest.main()
