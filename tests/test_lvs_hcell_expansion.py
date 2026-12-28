"""Automatic expansion choices, report scope, and statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS AUTO EXPAND"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.lvs_hcell_expansion.duplicate"


class LvsHcellExpansionTests(CrossParserChecks):
    def test_wrapped_fields(self):
        src = ("lVs\nauto expand\nhCell // options\r\n+6.25e-1\n"
               "FiLl\nno_mc\nrePort\n99.875 FiLL")
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
        marker, value, fill, report = node.arguments
        self.assertEqual((marker.kind, marker.arguments, marker.source_text), ("HCELL", [], "hCell"))
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual((value.value, value.source_text), (.625, "+6.25e-1"))
        self.assertEqual((fill.kind, fill.source_text), ("FILL", "FiLl\nno_mc"))
        flag, = fill.arguments
        self.assertEqual((flag.kind, flag.source_text), ("NO_MC", "no_mc"))
        self.assertEqual((report.kind, report.source_text), ("REPORT", "rePort\n99.875 FiLL"))
        limit, reported_fill = report.arguments
        self.assertIsInstance(limit, ast.NumberLiteral)
        self.assertEqual((limit.value, limit.source_text), (99.875, "99.875"))
        self.assertEqual((reported_fill.kind, reported_fill.arguments, reported_fill.source_text),
                         ("FILL", [], "FiLL"))

    def test_independent_modes(self):
        for suffix in ("hCeLl", "hcElls"):
            for expansion, report in (("pReset", "None"), ("ALL", "preSet"), ("none", "All")):
                with self.subTest(suffix=suffix, expansion=expansion):
                    src = f"{HEAD} {suffix} {expansion} fill report {report} fill"
                    self.check(src)
                    tree, _ = self.trees(src)
                    marker, mode, fill, clause = tree.statements[0].arguments
                    report_mode, report_fill = clause.arguments
                    self.assertEqual(clause.kind, "REPORT")
                    for option, word in ((marker, suffix), (mode, expansion), (fill, "fill"),
                                         (report_mode, report), (report_fill, "fill")):
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.arguments, option.source_text), (word.upper(), [], word))

    def test_open_threshold_intervals(self):
        for position in ("HCELLS", "HCELL .3125 REPORT"):
            for value in ("0", "-.75", "100", "+1e2", "100.0001"):
                with self.subTest(position=position, value=value):
                    src = f"{HEAD} {position}\n{value} FILL"
                    self.trees(src)
                    self.check(src, INVALID, value)
                    self.check(src, INVALID, value, strict=False)
        src = HEAD + " HCELLS -12 FILL NO_MC REPORT (-7.25)"
        self.trees(src)
        self.check_diagnostics(src, [(INVALID, "error", src.index(s), src.index(s)+len(s))
                                     for s in ("-12", "(-7.25)")])

    def test_once_across_both_spellings(self):
        a = HEAD + " HCELL 68.125 FILL"
        b = HEAD + " HCELLS 49.5 REPORT ALL FILL"
        self.check(a + " " + b, DUPLICATE, b, strict=False)
        arms = "#IFDEF Sparse\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(arms)
        self.check(arms)
        self.check(arms + "\n" + a, DUPLICATE, a)
        partial = "#IFDEF Dense\n" + b + "\n#ENDIF\n" + a
        self.check(partial, DUPLICATE, a, strict=False, severity="warning")
        self.check(partial, DUPLICATE, a)

    def test_neighbors(self):
        prefix = "LAYER Wire 26\n"
        for body, tail in (("HCELL 24.3", "FILL = COPY Wire"),
                           ("HCELLS ALL FILL", "NO_MC::X = COPY Wire"),
                           ("HCELLS 38 FILL", "REPORT { COPY Wire }"),
                           ("HCELL NONE FILL NO_MC", "REPORT::rule { COPY Wire }"),
                           ("HCELL ALL REPORT 36.5", "Fill::Current = COPY Wire"),
                           ("HCELLS 4.125 REPORT NONE", "Wire AND Wire"),
                           ("HCELLS 4.125", "HCELL TileA TileB")):
            row = HEAD + " " + body
            for gap in (" ", "\n"):
                with self.subTest(body=body, tail=tail, gap=gap):
                    src = prefix + row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    _, directive, following = tree.statements
                    self.assertEqual((directive.source_text, following.source_text), (row, tail))

    def test_malformed_options(self):
        for body, site in (
            ("", ""), (" HCELL", ""), (" HCELLS REPORT 64", "REPORT"),
            (' "HCELLS" ALL', '"HCELLS"'), (" HCELL::tag 75", "HCELL"),
            (" HCELLS preset::option", "preset"), (" HCELL FILL", "FILL"),
            (" HCELL 64 NO_MC", "NO_MC"), (" HCELLS 38 FILL\nFILL", "FILL"),
            (" HCELL NONE FILL NO_MC NO_MC", "NO_MC"), (" HCELLS 68\nREPORT", ""),
            (" HCELLS 32 REPORT FILL", "FILL"), (" HCELL 45 REPORT 21 FILL NO_MC", "NO_MC"),
            (" HCELL 30 REPORT ALL\nREPORT\n18", "REPORT"), (" HCELLS ALL REPORT NONE FILL FILL", "FILL"),
            (" HCELLS PRESET\n9", "9"), (" HCELL 54 + 2", "+"), (" HCELL 54 REPORT (32", ""),
            (' HCELL 72 REPORT "35"', '"35"'), (" HCELLS 2 FILL::suffix", "FILL"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + body, "validation.parse_error", site)

    def test_recovery(self):
        for body, tail in (("", "HCELLS = COPY Base"),
                           ("", "HCELL TileX CellY"),
                           (" HCELL", "PRESET::Next = COPY Base"),
                           (" HCELLS 24 REPORT", "ALL { COPY Base }"),
                           (" HCELLS 15 REPORT", "1 AND Base"),
                           (" HCELL 14 REPORT", "(1) AND Base"),
                           (" HCELL 19 FILL\nNO_MC\nNO_MC", "HCELL A1 B1"),
                           (" HCELLS 37\nREPORT 18\nREPORT\nALL", "LAYER Next 33"),
                           (" HCELL 4 REPORT 3 FILL NO_MC", "REPORT = COPY Base"),
                           (" HCELLS 15 REPORT [ Fake = 42 ]", "FILL::rule { COPY Base }"),
                           (" HCELL 27 REPORT (12", "Wire = COPY Base"),
                           (" HCELL 45 REPORT::", "Next = COPY Base"),
                           (" HCELL 16 REPORT FILL bad::", "FILL::Next = COPY Base")):
            row = HEAD + body
            for gap in ((" ", "\n") if not body.endswith("::") else ("\n",)):
                with self.subTest(body=body, tail=tail, gap=gap):
                    src = row + gap + tail
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(s["type"], offsets(s)) for s in root["statements"]],
                                         [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row+gap), len(src)))])
