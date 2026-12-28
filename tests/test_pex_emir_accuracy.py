"""Selector ownership at PEX NETLIST EMIR_RES statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST EMIR_RES"


class PexEmirAccuracyTests(CrossParserChecks):
    def test_keyword_and_numeric_names(self):
        setup = 'LAYER Mask 21\nLAYER "42" 22\nLAYER ALL::03 23\n'
        names = ('Mask', '"42"', 'ALL::03', '"ALL*"')
        body = HEAD + " " + " ".join(names)
        tail = 'MASK SVDB DIRECTORY "ResultDir" CCI'
        src = setup + body + " " + tail
        tree, _ = self.trees(src)
        request, kept = tree.statements[-2:]
        self.assertEqual((request.source_text, kept.source_text), (body, tail))
        self.assertEqual(tuple(arg.source_text for arg in request.arguments), names)
        self.check(src)

    def test_prefix_keeps_last_selector(self):
        for selector in ("ALL", '"Line*" Branch::5'):
            body = HEAD + " " + selector
            for tail in ("AND 3 > 1", "AND 3 LAYER::4", "AND Mask 3", "AND 3 Mask", "INSIDE EDGE 3 4",
                         "NOT INSIDE EDGE 3 4", "NOT ANGLE 3 > 1", "NOT RECTANGLE 3"):
                with self.subTest(selector=selector, tail=tail):
                    tree, _ = self.trees(body + " " + tail)
                    request, kept = tree.statements
                    self.assertEqual((request.source_text, kept.source_text), (body, tail))

    def test_following_operation_keeps_its_input(self):
        for tail in ("3 AND 4 CONNECTED", "3 INSIDE EDGE 4", "3 AND COPY 4", "3 AND > 1",
                     "3 OR 4 5", "3 AREA < 8", "(3) PERIMETER > 2", "3 SIZE BY 2",
                     "3 RECTANGLE", "3 WITH WIDTH > 1", "3 WITH AREA > 1", "3 WITH LENGTH > 1",
                     "3 WITH EDGE (INSIDE EDGE 4 5)",
                     '3 NET "PinA"', "3 COPY"):
            for selector, gap in (("ALL", " "), ('"Wire*"', "\n")):
                with self.subTest(selector=selector, tail=tail):
                    body = HEAD + " " + selector
                    src = body + gap + tail
                    tree, _ = self.trees(src)
                    request, kept = tree.statements
                    self.assertEqual((request.source_text, kept.source_text), (body, tail))
                    self.check(src)

    def test_names_before_operations(self):
        body = HEAD + " ALL"
        tail = "InputA OR 4 5"
        request, kept = self.trees(body + " " + tail)[0].statements
        self.assertEqual((request.source_text, kept.source_text), (body, tail))
        for tail in ("InputA AND InputB SINGULAR", "InputA INSIDE EDGE InputB",
                     "InputA COPY\nLAYER NextLayer 8"):
            with self.subTest(tail=tail):
                body = HEAD + " TrackA"
                tree, _ = self.trees(body + " " + tail)
                self.assertEqual([s.source_text for s in tree.statements], [body, *tail.splitlines()])

    def test_missing_selector_does_not_take_operation_input(self):
        for tail in ("3 AND 4 CONNECTED", "3 INSIDE EDGE 4", "(3) COPY"):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                request, kept = self.trees(src)[0].statements
                self.assertEqual((request.arguments, kept.source_text), ([], tail))
                self.check(src, "semantic.directive.missing_argument", HEAD)

    def test_recovery_preserves_next_statement(self):
        for suffix, site, tail in (
            ("ALL Mask", "Mask", "3 AND 4 CONNECTED"),
            ("TrackA ALL", "ALL", "3 INSIDE EDGE 4"),
            ("TrackA 2.5", "2.5", "AND 3 > 1"),
            ("ALL 1.5", "1.5", "OR 3 4"),
            ("ALL 4e2", "4e2", "3 COPY"),
            ("7", "7", "3 WITH WIDTH > 1"),
            ("TrackA::", "::", "3 AREA < 2"),
        ):
            with self.subTest(suffix=suffix, tail=tail):
                bad = HEAD + " " + suffix
                src = bad + " " + tail
                self.check(src, "validation.parse_error", site)
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual(len(diagnostics), 1)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                    self.assertEqual(offsets(right), (len(bad) + 1, len(src)))
