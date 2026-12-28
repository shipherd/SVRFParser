"""Recovery at same-line statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class UnknownRecoveryTests(CrossParserChecks):
    def assert_recovers(self, bad, following, code="parser.unrecognized_statement"):
        src = bad + " " + following
        tree, diagnostics = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(error.skipped_text, bad)
        self.assertEqual([d.code for d in diagnostics], [code])
        self.assertEqual(kept.source_text, following)
        expected = parse(following, strict=True).statements[0].to_dict(False)
        self.assertEqual(kept.to_dict(False), expected)
        if os.getenv("SVRF_NATIVE_EXE"):
            first, last = json.loads(self.native(src, "--ast"))["statements"]
            self.assertEqual(first["skipped_text"], bad)
            self.assertEqual(last, expected)

    def test_unknown_before_definition_or_command(self):
        for bad in (";", "BAD X"):
            for following in ('R { COPY 1 }', '"R" { COPY 1 }', 'X = COPY 1',
                              '"X" = COPY 1', '7 = COPY 1', 'PRECISION 1000', 'LAYER K 7'):
                with self.subTest(bad=bad, following=following):
                    self.assert_recovers(bad, following)
        self.assert_recovers(";", "COPY 1")

    def test_missing_variable_name(self):
        for following in ("X = COPY 1", "R { COPY 1 }", "Scope::X = COPY 1"):
            with self.subTest(following=following):
                self.assert_recovers("VARIABLE", following, "parser.parse_error")

    def test_compact_fields_are_not_commands(self):
        for src in ("BAD X PRECISION::P", "; PRECISION-X"):
            with self.subTest(src=src):
                tree, _ = parse_with_diagnostics(src)
                error, = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(error.source_text, src)

    def test_valid_operands(self):
        for src in ("VARIABLE V 1", "VARIABLE Scope::V ENVIRONMENT", "X = A AND PRECISION"):
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [src])
