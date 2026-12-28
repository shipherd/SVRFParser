"""Report paths, ordered options, statement ownership and recovery."""

import json
import os

from svrf_parser import ast, lvs_hcell_report, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS HCELL REPORT"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"


class LvsHcellReportTests(CrossParserChecks):
    def assert_site(self, node, src, raw):
        start = src.index(raw)
        self.assertEqual((node.source_text, node.start_offset, node.end_offset), (raw, start, start+len(raw)))
        for pos, line, col in ((start, node.line, node.col), (start+len(raw), node.end_line, node.end_col)):
            self.assertEqual((line, col), (1+src.count("\n", 0, pos), pos-src.rfind("\n", 0, pos)))

    def test_head_and_paths(self):
        self.assertEqual(lvs_hcell_report.HEADS, {tuple(HEAD.split())})
        for suffix in ("REPORTS", '"REPORT"', "REPORT::File", "REPORT = COPY 1", "REPORT { COPY 2 }"):
            self.assertIsNone(match_tokens(Lexer("LVS HCELL " + suffix).tokens(), 0))
        for raw in ("Mixed.Out", "007", "../Run-6/Cells", "$Batch/Out+$Tag", "${Run}/A/$Name",
                    "Layer/Report", "By/Branch", "With::Scope", "HCELL:File", "LVS::REPORT",
                    "Cost$Tag", "C:/Temp/Unit-7", '"By"', "'WITH'", '"$Dest/Two Words"'):
            with self.subTest(raw=raw):
                body = " // wrap\r\n  ".join(("lVs", "Hcell", "rEport", raw))
                src = "  " + body + " // tail"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertIsNone(node.property_block)
                self.assert_site(node, src, body)
                name, = node.arguments
                self.assert_site(name, src, raw)
                if raw.startswith(('"', "'")):
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, raw[1:-1])
                else:
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, raw)
                self.assertEqual(list(lvs_hcell_report.fields(node)), [("literal", name)])
                self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(name), "literal")

    def test_optional_phrases(self):
        for group in ("", "hCell", "Rejection"):
            for count in ("", "1", "+12", "2.0e2"):
                with self.subTest(group=group, count=count):
                    by = "bY /* pair */ " + group if group else ""
                    expanded = "wiTh // count\r\n eXpanded\n " + count if count else ""
                    body = "\n  ".join(filter(None, (HEAD, "MiX.out", by, expanded)))
                    src = "\t" + body + " /* tail */"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assert_site(node, src, body)
                    name, *flags = node.arguments
                    self.assertEqual(name.name, "MiX.out")
                    self.assert_site(name, src, "MiX.out")
                    roles = [("literal", name)]
                    if group:
                        option = flags.pop(0)
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.arguments), ("BY " + group.upper(), []))
                        self.assert_site(option, src, by)
                        roles.append(("literal", option))
                    if count:
                        option = flags.pop(0)
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual(option.kind, "WITH EXPANDED")
                        self.assert_site(option, src, expanded)
                        value, = option.arguments
                        self.assertIsInstance(value, ast.NumberLiteral)
                        self.assertEqual(value.value, float(count))
                        self.assert_site(value, src, count)
                        roles.append(("scalar", value))
                        self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(value), "scalar")
                    self.assertFalse(flags)
                    self.assertEqual(list(lvs_hcell_report.fields(node)), roles)

    def test_value_diagnostics(self):
        self.check(HEAD, MISSING, HEAD)
        for raw in ('""', "''", "$", "${}", "Run/${Bad", '"Run/$/Dir"', '"${}/Out"'):
            with self.subTest(raw=raw):
                src = HEAD + " " + raw + " BY HCELL"
                self.trees(src)
                self.check(src, INVALID, raw)
        for raw in ("0", "-1", "(-4)", "- /* sign */\n 3", "2.75", ".1e0", "1e999", "1e-999"):
            with self.subTest(raw=raw):
                src = HEAD + " File WITH EXPANDED " + raw
                self.trees(src)
                self.check(src, INVALID, raw)
        src = HEAD + ' "" BY REJECTION WITH EXPANDED -2'
        self.check_diagnostics(src, [(INVALID, "error", src.index('""'), src.index('""')+2),
                                     (INVALID, "error", len(src)-2, len(src))])

    def test_syntax(self):
        for fields, site in (
            ("BY HCELL", "BY"), ("WITH EXPANDED 1", "WITH"), ('"Open', '"Open'), ("[ X = 1 ]", "["),
            ("Out More", "More"), ('Out "BY"', '"BY"'), ("Out BY", ""), ("Out BY REJECT", "REJECT"),
            ('Out BY "HCELL"', '"HCELL"'), ("Out BY HCELL::Tag", "HCELL"), ("Out BY::Other", "BY"),
            ("Out BY REJECTION BY HCELL", "BY"), ("Out BY HCELL BY HCELL", "BY"),
            ("Out WITH", ""), ("Out WITH EXPAND", "EXPAND"), ("Out WITH EXPANDED", ""),
            ("Out WITH EXPANDED::N", "EXPANDED"), ("Out WITH::Other", "WITH"),
            ("Out WITH EXPANDED '3'", "'3'"), ("Out WITH EXPANDED Limit", "Limit"),
            ("Out WITH EXPANDED $N", "$"), ("Out WITH EXPANDED 2 + 1", "+"),
            ("Out WITH EXPANDED (7", ""), ("Out WITH EXPANDED 4 2", "2"),
            ("Out WITH EXPANDED 2 BY HCELL", "BY"), ("Out WITH EXPANDED 3\nWITH EXPANDED 2", "WITH"),
        ):
            with self.subTest(fields=fields):
                self.check(HEAD + " " + fields, SYNTAX, site)

    def test_adjacent_statements(self):
        for suffix in ("", " Out", " Out BY HCELL", " Out BY REJECTION WITH EXPANDED 2"):
            row = HEAD + suffix
            for gap, following in ((" ", "LAYER Kept 7"), ("\n", "HCELL A B"), (" ", "BY = COPY 1"),
                                   ("\n", "WITH::Name { COPY 2 }"), (" ", "WITH = COPY 2"),
                                   (" ", "1 AND 2"), ("\n", "(1) AND 2"), (" ", "AND 1 2"),
                                   ("\n", "1 WITH WIDTH < 3"), (" ", "WITH WIDTH 1 < 3"),
                                   ("\n", "[PROPERTY\nX = 7\n]"), ("\n", "#IFDEF Opt\n#ENDIF")):
                with self.subTest(row=row, following=following):
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    report, kept = tree.statements
                    self.assertEqual((report.source_text, kept.source_text), (row, following))
                    self.check_diagnostics(src, [] if suffix else [(MISSING, "error", 0, len(row))])

    def test_recovery(self):
        for bad, site, gap, following in (
            ("Data::", "::", "\n", "Kept = COPY 1"),
            ('"Unclosed', '"Unclosed', "\n", "LAYER Kept 9"),
            ("Out BY", "HCELL", " ", "HCELL LeftA RightB"),
            ("Out BY", "REJECTION", "\n", "REJECTION = COPY 1"),
            ("Out BY HCELL BY\n HCELL", "BY", " ", "WITH::Kept { COPY 1 }"),
            ("Out WITH", "EXPANDED", " ", "EXPANDED = COPY 1"),
            ("Out WITH EXPANDED", "1", " ", "1 AND 2"),
            ("Out WITH EXPANDED", "(", "\n", "(1) AND 2"),
            ("Out WITH EXPANDED 1\nWITH EXPANDED 3", "WITH", " ", "LAYER Next 8"),
            ("Out BY REJECTION [ inner = COPY 1 ]", "[", " ", "HCELL LeftA RightB"),
            ("Out BY::", "BY", "\n", "Kept = COPY 1"),
            ("Out WITH EXPANDED (5", "LAYER", " ", "LAYER Next 6"),
        ):
            with self.subTest(bad=bad, following=following):
                row = HEAD + " " + bad
                src = row + gap + following
                pos = len(row+gap) if following.startswith(site) else row.rindex(site)
                self.check_diagnostics(src, [(SYNTAX, "error", pos, pos+len(site))])
                # A standalone expression is not a declaration for the deck-level check.
                self.check_diagnostics(src + "\nLAYER AnchorLayer 19", [
                    ("parser.parse_error", "warning", pos, pos+len(site)),
                    ("semantic.error_node", "error", 0, len(row))], strict=False)
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, following))
                if os.getenv("SVRF_NATIVE_EXE"):
                    left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(row))))
                    self.assertEqual((right["type"], offsets(right)),
                                     (type(kept).__name__, (len(row+gap), len(src))))
