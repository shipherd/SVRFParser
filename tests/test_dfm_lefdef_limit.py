"""DFM LEFDEF warning count syntax and statement ownership."""

import json
import os

from svrf_parser import ast, dfm_lefdef_limit, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DFM LEFDEF WARNING LIMIT"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class DfmLefdefLimitTests(CrossParserChecks):
    def test_exact_head(self):
        self.assertEqual(dfm_lefdef_limit.HEADS, {tuple(HEAD.split())})
        for tail in ('"WARNING" LIMIT 7', 'WARNING "LIMIT" 7', "WARNINGS LIMIT 7",
                     "WARNING LIMITS 7", "WARNING::Kind LIMIT 7", "WARNING\nLIMIT = COPY 1",
                     "WARNING\nLIMIT { COPY 1 }"):
            with self.subTest(tail=tail):
                src = "DFM LEFDEF " + tail
                command, _ = match_tokens(list(Lexer(src).tokens()), 0)
                self.assertNotEqual(command.name, HEAD)

    def test_count_and_spans(self):
        for field, expected in (("1", 1), ("+\n23", 23), ("31.0", 31), (".47E+2", 47)):
            for gap in (" ", " /* gap */ ", " // wrap\r\n "):
                with self.subTest(field=field, gap=gap):
                    row = gap.join(("dFm", "LeFdeF", "warning", "LiMit", field))
                    src = "  " + row + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    value, = node.arguments
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual((value.source_text, value.value), (field, expected))
                    self.assertEqual((value.start_offset, value.end_offset), (src.index(field), 2 + len(row)))

    def test_positive_integer(self):
        for field in ("0", "-9", "- // wrap\n 3", "0.75", "+4.125", "32e-1"):
            with self.subTest(field=field):
                src = HEAD + "\n" + field
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].arguments[0].source_text, field)
                self.check(src, INVALID, field)
                self.check(src, INVALID, field, strict=False)

    def test_following_statements_and_missing_count(self):
        self.check(HEAD, MISSING, HEAD)
        for following in ("LIMIT = COPY 9", "Layer::Out = COPY 7", '"Rule A" { COPY 13 }',
                          "LAYER Keep 18", "1 AND 2", "(1 AND 2) AND 3", "COPY 17",
                          'LAYOUT PATH "MiXeD/Top.def"', HEAD.lower() + " 8"):
            for gap in (" ", " // next\r\n "):
                for row in (HEAD, HEAD + " 29"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src, MISSING if row == HEAD else None, row)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, following))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(row), len(row + gap)))
                        self.assertEqual(len(node.arguments), int(row != HEAD))

    def test_malformed_count(self):
        for field, bad in (("ALL", "ALL"), ('"17"', '"17"'), ("countVar", "countVar"),
                           ("3units", "3units"), ("+", "+"), ("- bad", "-"), ("3 + 2", "+"),
                           ("4, 5", ","), ("9\n12", "12"), ("17 extra", "extra"),
                           ("(4 * 2)", "("), ("[inner = 3]", "[")):
            with self.subTest(field=field):
                self.check(HEAD + " " + field, SYNTAX, bad)

    def test_recovery_preserves_next_statement(self):
        for field, site in (("ALL", "ALL"), ("+", "+"), ("7\n16\n18", "16"),
                            ("(3 + 2)", "("), ("4 [inner = 7]", "["), ("5 Bad::Layer", "Bad")):
            for gap in (" ", "\n"):
                for tail in ("Limit::Kept = COPY 9", "RuleB { COPY 1 }", "LAYER Keep 7",
                             "1 AND 2", HEAD + " 13"):
                    with self.subTest(field=field, gap=gap, tail=tail):
                        self.assert_recovery(field, site, gap, tail)
        self.assert_recovery("Bad::", "Bad", "\n", "Kept = COPY 7")

    def assert_recovery(self, field, site, gap, tail):
        row = HEAD + " " + field
        src = row + gap + tail
        tree, diagnostics = parse_with_diagnostics(src)
        at = row.rindex(site)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics],
                         [("parser.parse_error", at, at + len(site))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in native["statements"]],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])
