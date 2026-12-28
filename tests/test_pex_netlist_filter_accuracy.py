"""PEX NETLIST FILTER choices, quoted selectors and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST FILTER "


class PexNetlistFilterAccuracy(CrossParserChecks):
    def split_filter(self, tail, gap, following):
        row = HEAD + tail
        src = row + gap + following
        tree, _ = self.trees(src)
        self.check(src)
        first, second = tree.statements
        self.assertEqual((first.source_text, second.source_text), (row, following))
        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))
        return first.arguments

    def reject_filter(self, tail, site, gap, following):
        row = HEAD + tail
        src = row + gap + following
        start = row.rindex(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
        tree, diagnostics = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, following))
        warning, = diagnostics
        self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                         ("parser.parse_error", start, start + len(site)))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(row))))
            self.assertEqual((right["type"], offsets(right)),
                             (type(kept).__name__, (len(row + gap), len(src))))

    def test_quoted_keywords_are_names_not_flags(self):
        for component, model in (("Layout", "Short"), ("SHORT", "Source"), ("Source", "Layout")):
            with self.subTest(component=component):
                tail = f'"{component}"("{model}") source short'
                selector, side, action = self.split_filter(tail, " ", 'LAYOUT PATH "out.gds"')
                for name, expected in ((selector.component_type, component), (selector.component_subtype, model)):
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, expected)
                self.assertEqual((side.kind, action.kind), ("SOURCE", "SHORT"))
        for field in ('"LAYOUT"', '"Source"', '"SHORT"'):
            self.reject_filter("Q " + field, field, " ", "LAYER Next 8")

    def test_unterminated_parts(self):
        for tail, site in (('"Open', '"Open'), (r'"End\"', r'"End\"'), ('Lib::"Open', '"Open'),
                           ('Q("Open', '"Open'), ('Q(A:"Open', '"Open')):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, "validation.parse_error", site)
                self.reject_filter(tail, site, "\n", "LAYER Next 8")
        self.trees(HEAD + r'"Esc\"aped"("Model\\") SHORT')

    def test_layout_before_text_commands(self):
        for gap in (" ", " // wrap\r\n"):
            for following in ("TEXT DEPTH ALL", "TEXT LAYER 8", "TEXT\nPRINT MAXIMUM 4"):
                with self.subTest(gap=gap, following=following):
                    _, side = self.split_filter("Q(Blue) Layout", gap, following)
                    self.assertEqual(side.kind, "LAYOUT")
            for following in ("LAYOUT TEXT Tag 1 2 3", "LAYOUT PATH Length.net", "SOURCE PRIMARY Core"):
                with self.subTest(gap=gap, following=following):
                    self.assertEqual(len(self.split_filter("Q", gap, following)), 1)

    def test_complete_prefix_does_not_take_a_selector_or_flag(self):
        for tail in ('"Source"', "Q(Blue)", "Q SOURCE", "Q LAYOUT SHORT"):
            for following in ("AND 1 2", "AND 1 > 1", "INSIDE EDGE 1 2", "NOT INSIDE 1 2",
                              "NOT RECTANGLE 1", "NOT AREA 1 > 3", "NOT WITH WIDTH 1 > 2", "NOT ANGLE 1 > 2"):
                with self.subTest(tail=tail, following=following):
                    self.split_filter(tail, " ", following)

    def test_preserve_layer_inputs(self):
        for following in ("1 COPY", "(1) COPY", "1 SIZE BY 2", '1 NET "Tap"', "1 WITH WIDTH < 2",
                          "1 AND > 1", "1 AND 2 CONNECTED", "(1) OR 2", "1 RECTANGLE", "1 NOT RECTANGLE",
                          "1 NOT AREA > 3", "1 NOT WITH WIDTH > 2", "1 NOT ANGLE > 2"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    self.split_filter("Q", gap, following)
                    self.reject_filter("Q SOURCE LAYOUT", "LAYOUT", gap, following)

    def test_recovery_ignores_nested_definitions_and_qualified_heads(self):
        for tail, site in (("Q(Bad = COPY 1)", "Bad"), ("Q(Blue) (Bad = COPY 1)", "("),
                           ("Q(Blue LAYER)", "LAYER"), ("Q SHORT Extra::LAYER", "Extra")):
            with self.subTest(tail=tail):
                self.reject_filter(tail, site, " ", "LAYER Next 8")

    def test_dangling_qualifier_before_an_independent_statement(self):
        for tail, sep in (("Q::", "::"), ("Q(Blue:", ":")):
            for following in ("LAYER Next 8", 'LAYOUT PATH "out.gds"', "Keep = COPY 1", "1 COPY"):
                with self.subTest(tail=tail, following=following):
                    self.reject_filter(tail, sep, " ", following)
        for tail in ("Q:: Layer SHORT", "Q:: Layer(Blue)", "Q(Blue: Layer)", "Q::\nBlue SOURCE"):
            with self.subTest(tail=tail):
                self.split_filter(tail, " ", "LAYER Next 8")
