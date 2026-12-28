"""Literal values and operation boundaries for global ratio report settings."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "DRC NAR RDB "
PREFIX = HEAD + "FILE PREFIX "
SYNTAX = "validation.parse_error"


class NarRdbEdges(CrossParserChecks):
    def assert_split(self, row, gap, following):
        src = row + gap + following
        tree, _ = self.trees(src)
        first, second = tree.statements
        self.assertEqual((first.source_text, second.source_text), (row, following))
        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))
        return first

    def test_flags_and_paths_before_prefix_operations(self):
        for field, expected in (("dEtAiLeD yEs", "YES"), ("ALL LAYERS nO", "NO"),
                                ('FILE PREFIX "MiX 28/log-?/"', "MiX 28/log-?/")):
            row = HEAD + field
            wrapped = "AND 21\n" + " " * (len(row)+3) + "24"
            for op in ("NOT INSIDE EDGE 21 24", "NOT INTERACT 21 24", "NOT WITH WIDTH 21 > 2",
                       "AND 21 > 2", "NOT AREA 21 > 2", "AND 21 LAYER::K28",
                       wrapped, "COPY 21", "SIZE 21 BY 2"):
                with self.subTest(field=field, op=op):
                    node = self.assert_split(row, " ", op)
                    option, = node.arguments
                    value, = option.arguments
                    self.assertEqual(value.value if isinstance(value, ast.StringLiteral) else value.kind, expected)

    def test_following_infix_keeps_its_input(self):
        for op in ("21 WITH WIDTH > 3", "(COPY 21) WITH WIDTH > 3", "21 AND > 2",
                   "21 NET INTERACT 24 > 1", "21 NOT INSIDE EDGE 24", "21 AREA > 2",
                   'ALL::K28 TOUCH EDGE 24 ENDPOINT ONLY', '"K28" AND 24 CONNECTED',
                   '21 NET "K28"', "21 COPY", "(21) SIZE BY 2", "21 ANGLE >= 3",
                   "21 AND COPY 24", "21 NOT AREA > 2", "File:: Wire28 AND 24"):
            for gap in (" ", " // wrap\r\n"):
                with self.subTest(op=op, gap=gap):
                    self.assert_split(HEAD + "DETAILED NO", gap, op)

    def test_wrapped_qualified_prefix(self):
        for raw, name in (('ALL::\n"Folder 28/"', 'ALL::"Folder 28/"'),
                          ("File: /* gap */ Part28", "File:Part28"),
                          ('"K28"::\n04', '"K28"::04')):
            with self.subTest(raw=raw):
                node = self.assert_split(PREFIX + raw, " ", "AND 21 24")
                value, = node.arguments[0].arguments
                self.assertIsInstance(value, ast.TraceName)
                self.assertEqual((value.name, value.source_text), (name, raw))

    def test_following_qualified_definitions(self):
        for following in ("DETAILED::\nBit28 = COPY 21", 'FILE ::\n"Key 28" { COPY 21 }'):
            with self.subTest(following=following):
                self.assert_split(HEAD + "ALL LAYERS YES", " ", following)

    def test_recovery_before_statement(self):
        for row, site, op in ((PREFIX + "Stem28::", "::", "21 WITH WIDTH > 3"),
                              (PREFIX + "Stem28:", ":", "21 AND > 2"),
                              (HEAD + "DETAILED YES::X28", "YES", "21 NET INTERACT 24 > 1"),
                              (HEAD + 'ALL LAYERS "NO"', '"NO"', "(COPY 21) WITH WIDTH > 3"),
                              (PREFIX + "Dir28/COPY/", "/", "LAYER Kept28 21"),
                              (PREFIX + "COPY/Dir28/", "/", "LAYER Kept28 21"),
                              (PREFIX + "$LAYER/Dir28/", "$", "LAYER Kept28 21"),
                              (PREFIX + "Dir28 ::", "::", "LAYER Kept28 21"),
                              (PREFIX + "Dir28 ::", "::", "Out28 = COPY 21"),
                              (PREFIX + "Dir28 ::", "::", "21 WITH WIDTH > 3")):
            with self.subTest(row=row, op=op):
                src = row + "\n" + op
                start = row.index(site)
                self.check_diagnostics(src, [(SYNTAX, "error", start, start + len(site))])
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                 [("parser.parse_error", start, start + len(site))])
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, op))
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                     [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row)+1, len(src)))])
