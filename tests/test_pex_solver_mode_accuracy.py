"""Solver-mode selectors and ownership of adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MODE = "PEX FIELDSOLVER MODE "


class SolverModeAccuracyTests(CrossParserChecks):
    def test_prefix_operation_keeps_last_name(self):
        for fields, last in (
            ('200 NETS LAYOUTNAMES RECURSIVE\n"FeedA"', '"FeedA"'),
            ('600 NETS "FeedA" "FeedB"', '"FeedB"'),
            ('MEMS EXCLUDE_NETS SOURCENAMES TOPLEVEL TapA TapB', 'TapB'),
            ('600 LAYERS SheetA Recursive::SheetB', 'Recursive::SheetB'),
        ):
            for operation in ("AND 1 2", "AND 1 > 2", "INSIDE EDGE 1 2", "NOT RECTANGLE 1"):
                with self.subTest(fields=fields, operation=operation):
                    body = MODE + fields
                    tree, _ = self.trees(body + " " + operation)
                    node, following = tree.statements
                    self.assertEqual((node.source_text, following.source_text), (body, operation))
                    self.assertEqual(node.arguments[-1].source_text, last)

    def test_following_operation_keeps_its_input(self):
        for fields, operation in (
            ("200", "NETS AREA > 2"),
            ("MEMS", "LAYERS::Patch COPY"),
            ('600 NETS "FeedA"', "3 AND > 2"),
            ('600 NETS "FeedA"', "3 AND 4 5"),
            ('200 NETS TOPLEVEL "FeedB"', "(3 OR 4) SIZE BY 2"),
            ("600 EXCLUDE_NETS Tap", 'RECURSIVE NET "Node"'),
            ("600 EXCLUDE_NETS Tap", "4 AND 5 CONNECTED"),
            ("MEMS LAYERS Sheet", "Other WITH WIDTH < 2"),
            ("200 LAYERS Sheet", "5 RECTANGLE"),
            ("200 LAYERS Sheet", "6 ANGLE > 45"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(fields=fields, operation=operation, gap=gap):
                    body = MODE + fields
                    tree, _ = self.trees(body + gap + operation)
                    node, following = tree.statements
                    self.assertEqual((node.source_text, following.source_text), (body, operation))
                    self.assertEqual((node.end_offset, following.start_offset), (len(body), len(body + gap)))

    def test_modifier_slots(self):
        for fields, site in (
            ('MEMS EXCLUDE_NETS SOURCENAMES LAYOUTNAMES "Stub"', "LAYOUTNAMES"),
            ('600 EXCLUDE_NETS RECURSIVE TOPLEVEL "Stub"', "TOPLEVEL"),
            ('200 EXCLUDE_NETS TOPLEVEL SOURCENAMES "Stub"', "SOURCENAMES"),
            ('600 NETS "Feed" RECURSIVE', "RECURSIVE"),
            ('200 LAYERS TOPLEVEL Sheet', "TOPLEVEL"),
            ('600 NETS TOPLEVEL AND 1 2', "AND"),
        ):
            with self.subTest(fields=fields):
                self.check(MODE + fields, "validation.parse_error", site)
        tree, _ = self.trees(MODE + '600 EXCLUDE_NETS RECURSIVE TopLevel::Pin "SourceNames"')
        node, = tree.statements
        self.assertEqual([type(a) for a in node.arguments[2:]],
                         [ast.GeometryOption, ast.TraceName, ast.StringLiteral])

    def test_keyword_as_name_or_statement(self):
        for fields, following in (
            ("200 LAYERS Mask", 'MASK SVDB DIRECTORY "Scratch"'),
            ("600 EXCLUDE_NETS Mask", 'MASK SVDB DIRECTORY "Scratch"'),
            ("200", "NETS AND 1 2"),
            ('MEMS NETS "Tap"', "TOPLEVEL AND 3 4"),
        ):
            with self.subTest(fields=fields):
                body = MODE + fields
                tree, _ = self.trees(body + "\n" + following)
                self.assertEqual([n.source_text for n in tree.statements], [body, following])

    def test_recovery_keeps_entire_operation(self):
        for fields, operation, site in (
            ("600 NETS SOURCENAMES", "1 AREA < 2", "1"),
            ("200 NETS RECURSIVE", "3 AND 4 5", "3"),
            ("200 EXCLUDE_NETS RECURSIVE", "(3) COPY", "("),
            ("MEMS LAYERS", "5 SIZE BY 2", "5"),
            ("600 NETS Bare", "2 COPY", "Bare"),
            ('600 NETS "Tap" (Inner = COPY 1)', "COPY 2", "("),
        ):
            for gap in (" ", "\n"):
                with self.subTest(fields=fields, operation=operation, gap=gap):
                    body = MODE + fields
                    src = body + gap + operation
                    self.check(src, "validation.parse_error", site)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        failed, kept = root["statements"]
                        self.assertEqual((failed["type"], offsets(failed)), ("ErrorNode", (0, len(body))))
                        self.assertEqual(offsets(kept), (len(body + gap), len(src)))
