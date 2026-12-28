"""Layer lists next to operations, definitions and path directives."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets


HEADS = ("DRC PRINT AREA", "DRC PRINT PERIMETER", "DRC PRINT EXTENT")
MISSING = "semantic.directive.missing_argument"
KIND = "semantic.drc_print.layer_kind"
SYNTAX = "validation.parse_error"


class DrcPrintEdges(CrossParserChecks):
    def test_path_like_names_are_layers(self):
        for head in HEADS:
            for name in ('"q17/out.dat"', "q17.dat", '"007"'):
                with self.subTest(head=head, name=name):
                    row = head + " 5 " + name
                    self.check(row, "semantic.reference.undefined", name)
                    src = "LAYER " + name + " 6\n" + row
                    self.check(src)
                    layer = self.trees(src)[0].statements[-1].arguments[-1]
                    self.assertEqual(layer.source_text, name)
            self.check(head + " 5 ./q17", SYNTAX, ".")

    def test_adjacent_paths(self):
        for head in HEADS:
            for path in ("LAYOUT PATH", "DRC RESULTS DATABASE"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, path=path, gap=gap):
                        row = head + " 6"
                        tail = path + " Print/Area-7.dat"
                        src = row + gap + tail
                        self.check(src)
                        self.assertEqual([s.source_text for s in self.trees(src)[0].statements], [row, tail])
                        self.check(head + gap + tail, MISSING, head)
                        self.check(row + gap + path, MISSING, path)
                        self.check(path + gap + row, MISSING, path)
                        src = row + gap + "1 COPY\n" + tail
                        self.assertEqual([s.source_text for s in self.trees(src)[0].statements],
                                         [row, "1 COPY", tail])

    def test_mask_layer_or_command(self):
        declaration = "LAYER Mask 7\n"
        for head in HEADS:
            row = head + " Mask"
            self.check(declaration + row + " AND Mask 2")
            for following in ('MASK SVDB DIRECTORY "q17" CCI', "AND 2 Mask",
                              "COPY 2", "WITH WIDTH 2 > 0", 'NET 2 "q17"'):
                with self.subTest(head=head, following=following):
                    src = declaration + row + " " + following
                    self.check(src)
                    _, printed, kept = self.trees(src)[0].statements
                    self.assertEqual((printed.source_text, kept.source_text), (row, following))

    def test_layer_number_range(self):
        cases = []
        for head in HEADS:
            prefix = head + " 0 1048575 "
            for number in ("1e400", "1e-400", "9" * 320):
                src = prefix + number
                cases.append((src, [(KIND, "error", len(prefix), len(src))]))
        check_matrix(self, cases, strict=True)

    def test_operation_boundaries(self):
        for head in HEADS:
            row = head + " 7 8"
            for operation in ("1 AREA > 0", "(1) PERIMETER > 2", "1 ANGLE >= 3", "1 WITH WIDTH > 0",
                              "1 AND > 2", "1 AND COPY 2", "1 AND 2 CONNECTED", "1 SIZE BY 3", "1 COPY", '1 NET "q17"',
                              "AND 1 > 2", "AND 1 2", "INSIDE EDGE 1 2", "1 INSIDE EDGE 2",
                              "AREA 1 > 0", "WITH WIDTH 1 > 0", 'NET 1 "q17"', "COPY 1", "SIZE 1 BY 3"):
                for gap in (" ", " // wrap\r\n"):
                    with self.subTest(head=head, operation=operation, gap=gap):
                        src = row + gap + operation
                        first, second = self.trees(src)[0].statements
                        self.assertEqual((first.source_text, second.source_text), (row, operation))

    def test_missing_layer_before_operation(self):
        for head in HEADS:
            for operation in ("1 AREA > 0", "1 AND COPY 2", "1 WITH WIDTH > 0", "1 COPY"):
                with self.subTest(head=head, operation=operation):
                    self.check(head + " " + operation, MISSING, head)

    def test_qualified_layers(self):
        for head in HEADS:
            for name in ('DRC :: "n 7"', 'DRC\n::"n 7"', 'DRC::\n"n 7"'):
                with self.subTest(head=head, name=name):
                    src = 'LAYER DRC::"n 7" 6\n' + head + " " + name
                    self.check(src)
                    layer, = self.trees(src)[0].statements[-1].arguments
                    self.assertEqual((layer.name, layer.source_text), ("DRC::n 7", name))

    def test_recovery(self):
        for head in HEADS:
            for bad, site in (("(q17 = COPY 3)", "("), ("(1 AND 2)", "("), ("q17::", "::"), ("2,", ","),
                              ("7 q17/LAYER/r", "/"), ("7 COPY/q17", "/")):
                row = head + " " + bad
                start = row.index(site)
                for gap, tail in ((" ", "LAYOUT PATH Print/Area-7.dat"), ("\n", "1 AREA > 0")):
                    with self.subTest(head=head, bad=bad, tail=tail):
                        src = row + gap + tail
                        self.check_diagnostics(src, [(SYNTAX, "error", start, start+len(site))])
                        error, kept = parse_with_diagnostics(src)[0].statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row+gap), len(src)))])
