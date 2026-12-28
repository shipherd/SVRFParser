"""PEX net selectors, paths and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


XACT = "PEX XACT LEFDEF IGNORE WireA"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"


class PexExtractExcludeTests(CrossParserChecks):
    head = "PEX EXTRACT EXCLUDE"

    def test_selectors_names_and_spans(self):
        for selectors, names in (
            ((), ("WireA", "mixEd", "003", "Deck:7", "Group::RailB")),
            (("lAyOuTnAmEs",), ('"Block17/SubA/Tap??"', '"A Net"', "PEX::Net")),
            (("sOuRcEnAmEs",), ('"Core/Flag"', "Layer::Tap", 'Bus::"Bit 3"')),
            (("tOpLeVeL",), ("TopLevel::Data", '"RECURSIVE"', '"Ctrl/Port?"')),
            (("ReCuRsIvE",), ("LayoutNames::Pin", '"?Line?"', "RecursiveA")),
            (("LayoutNames", "TopLevel"), ("SourceNames2", '"Top/Cell/N?"', "Tap9")),
            (("SourceNames", "Recursive"), ("SourceNames:Net", "a::Recursive", '"?"')),
        ):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(selectors=selectors, gap=gap):
                    action = self.head.split()[-1].lower()
                    body = gap.join(("pEx", "exTract", action, *selectors, *names))
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, self.head.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    pos = src.index(action) + len(action)
                    for i, (arg, raw) in enumerate(zip(node.arguments, selectors + names, strict=True)):
                        pos += len(gap)
                        self.assertEqual((arg.start_offset, arg.end_offset), (pos, pos + len(raw)))
                        self.assertEqual(arg.source_text, raw)
                        if i < len(selectors):
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
                        elif raw.startswith('"'):
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw[1:-1])
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, raw)
                        pos += len(raw)

    def test_adjacent_commands_and_definitions(self):
        row = self.head + ' SOURCENAMES TOPLEVEL WireA RailB "UnitA/Sig?"'
        for following in (XACT, self.head + " RECURSIVE Other", "LAYER Kept 7",
                          "LayoutNames = COPY 1", "Recursive::Net = COPY 2",
                          "TOPLEVEL { COPY 3 }", "1 AND 2", "(1) AND 2"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual([arg.source_text for arg in first.arguments[2:]],
                                     ["WireA", "RailB", '"UnitA/Sig?"'])

    def test_invalid_selectors_and_names(self):
        for tail, site in (
            ("", ""), (" LAYOUTNAMES", ""), (" RECURSIVE", ""), (" SOURCENAMES TOPLEVEL", ""),
            (" LAYOUTNAMES SOURCENAMES NetA", "SOURCENAMES"),
            (" SOURCENAMES sourcenames NetA", "sourcenames"),
            (" TOPLEVEL RECURSIVE NetA", "RECURSIVE"),
            (" RECURSIVE LAYOUTNAMES NetA", "LAYOUTNAMES"),
            (" NetA TOPLEVEL NetB", "TOPLEVEL"), (" NetA\nSOURCENAMES NetB", "SOURCENAMES"),
            (" ?Pin", "?"), (" Rail?", "Rail?"), (" Deck::Sig?", "Sig?"),
            (" NetA,NetB", ","), (" Sub/Net", "/"), (" Line::", "::"),
        ):
            with self.subTest(tail=tail):
                self.check(self.head + tail, SYNTAX, site)

    def test_path_constraints_on_each_net(self):
        for selectors, bad in (
            ("", '""'), ("", '"Core?/Line"'), ("TOPLEVEL ", '"Unit/S?b/Line?"'),
            ("LAYOUTNAMES TOPLEVEL ", '"?/Unit/Line"'), ("RECURSIVE ", '"Unit/Line"'),
            ("SOURCENAMES RECURSIVE ", '"Unit/Sub/Line?"'),
        ):
            with self.subTest(selectors=selectors, bad=bad):
                src = self.head + " " + selectors + 'First ' + bad + ' "Last?" ' + XACT
                self.trees(src)
                self.check(src, INVALID, bad)

    def test_recovery_keeps_next_statement(self):
        for tail, following, site in (
            ("", XACT, "PEX"),
            (" LAYOUTNAMES TOPLEVEL", "RECURSIVE = COPY 1", "RECURSIVE"),
            (" TOPLEVEL", "1 AND 2", "1"),
            (" bad::", "Kept = COPY 2", "::"),
            (" RailZ:", "LAYER Kept 9", ":"),
            (" RailA TOPLEVEL Other", XACT, "TOPLEVEL"),
            (" RailA [ inner = 2 ]", XACT, "["),
            (" NetA Bad?", XACT, "Bad?"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, following=following, gap=gap):
                    row = self.head + tail
                    src = row + gap + following
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, following))
                    self.check(src, SYNTAX, site)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row + gap), len(src)))])


class PexExtractIncludeTests(PexExtractExcludeTests):
    head = "PEX EXTRACT INCLUDE"
