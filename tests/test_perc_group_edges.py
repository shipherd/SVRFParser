"""PERC GROUP selector ownership and recovery at neighboring statements."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class PercGroupSelectorEdges(CrossParserChecks):
    def test_qualified_and_quoted_selectors(self):
        row = 'PERC GROUP Select::Suite Layer :: "Probe One" Ns::\nRun "PERC GROUP"'
        tail = "PERC GROUP Next Run"
        src = row + " " + tail
        tree, _ = self.trees(src)
        self.check(src)
        group, following = tree.statements
        self.assertEqual((group.source_text, following.source_text), (row, tail))
        name, first, second, third = group.arguments
        self.assertEqual((name.name, first.value, second.name, third.value),
                         ("Select::Suite", "Layer::Probe One", "Ns::Run", "PERC GROUP"))

    def test_neighboring_operations(self):
        for proc in ('"Two Words"', "Layer::Probe"):
            row = "PERC GROUP Batch " + proc
            for tail in ("AND 7 8", "AND 7 > 2", "7 AND 8", "7 AREA > 2", "(COPY 7) AND 8"):
                with self.subTest(proc=proc, tail=tail):
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                    self.check(src)

    def assert_recovery(self, row, site, gap, tail):
        src = row + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])

    def test_dangling_selector_before_statement(self):
        for gap in (" ", "\r\n"):
            for tail in ("PERC GROUP Next Run", "LAYER Keep 7", "Out = COPY 7",
                         '"Rule A" { COPY 7 }', "7 AND 8", "7 AREA > 2"):
                with self.subTest(gap=gap, tail=tail):
                    self.assert_recovery("PERC GROUP Batch Ns::", "::", gap, tail)
        self.check("PERC GROUP Batch Ns::", "validation.parse_error", "::")

    def test_rejected_operands(self):
        for field, site, gap in (('"Open', '"Open', "\n"), ('Ns::"Open', '"Open', "\n"),
                                 ("(Inner = COPY 7)", "(", " "), (", Ns::Layer", ",", " ")):
            with self.subTest(field=field):
                self.assert_recovery("PERC GROUP Batch Run " + field, site, gap, "LAYER Keep 7")
