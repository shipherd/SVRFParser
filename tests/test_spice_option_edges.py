"""Option diagnostics must not change the ownership of adjacent operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets


HEAD = "LVS SPICE OPTION"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"


class SpiceOptionEdges(CrossParserChecks):
    def test_invalid_field_before_prefix_operation(self):
        cases = []
        for lead, field, kind in (("", "OddKey", ast.TraceName), (" f", '"S"', ast.StringLiteral),
                                  (" s", "'LAYER'", ast.StringLiteral), ("", '""', ast.StringLiteral)):
            for tail in ("AND 7 8", "OR (7) 8", "NOT INSIDE 7 8", "COPY 7"):
                with self.subTest(field=field, tail=tail):
                    prefix = HEAD + lead + " /* field */ "
                    row = prefix + field
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    directive, operation = tree.statements
                    self.assertEqual((directive.source_text, operation.source_text), (row, tail))
                    arg = directive.arguments[-1]
                    self.assertIsInstance(arg, kind)
                    if kind is ast.TraceName:
                        self.assertEqual(arg.name, field)
                    else:
                        self.assertEqual(arg.value, field[1:-1])
                    self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset),
                                     (field, len(prefix), len(row)))
                    cases.append((src, [(INVALID, "error", len(prefix), len(row))]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_only_invalid_field_reported_with_disabled_pins(self):
        prefix = "LVS SPICE ALLOW FLOATING PINS NO\n"
        for field, kind in (('"x"', ast.StringLiteral), ('"Odd Key"', ast.StringLiteral),
                            ("UnknownFlag", ast.TraceName)):
            with self.subTest(field=field):
                row = HEAD + " f\n" + field + ' "S" X'
                src = prefix + row + " " + HEAD + " s"
                tree, _ = self.trees(src)
                _, directive, following = tree.statements
                self.assertEqual((directive.source_text, following.source_text), (row, HEAD + " s"))
                self.assertEqual([type(arg) for arg in directive.arguments],
                                 [ast.GeometryOption, kind, ast.StringLiteral, ast.GeometryOption])
                for strict in (False, True):
                    self.check(src, INVALID, field, strict=strict)

    def test_operation_owns_left_operand(self):
        prefix = "LAYER S 7\nLAYER X::Part 9\n"
        for tail in ("S AND COPY 8", "S NOT INTERACT 8", "S INSIDE EDGE 8", "S AREA < 3",
                     "S WITH WIDTH < 2", 'S NET "tap"', "S COPY", "8 LENGTH > 2", "(S) OR 8",
                     '"S" AND 8', "X::Part NOT INSIDE S", "S ANGLE < 45", "S VERTEX > 3",
                     "S SIZE BY 1", "S AND > 1"):
            for flags, gap in (("", " "), (" f", " "), (" f", " // next\r\n")):
                with self.subTest(tail=tail, flags=flags, gap=gap):
                    row = HEAD + flags
                    src = prefix + row + gap + tail
                    tree, _ = self.trees(src)
                    directive, operation = tree.statements[2:]
                    self.assertEqual((directive.source_text, operation.source_text), (row, tail))
                    self.assertEqual((directive.end_offset, operation.start_offset),
                                     (len(prefix + row), len(prefix + row + gap)))
                    self.check(src, None if flags else MISSING, HEAD)

    def test_prefix_operation_after_flags(self):
        row = HEAD + " s X"
        for tail in ("AND 7 8", "NOT INTERACT 7 8", "INSIDE EDGE 7 8", "AREA 7 < 2", "COPY 7",
                     'NET 7 "tap"', "WITH WIDTH 7 > 2", "AND 7 > 1"):
            with self.subTest(tail=tail):
                src = row + " " + tail
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail])
                self.check(src)

    def test_recovery_preserves_next_statement(self):
        for bad, site, gap, tail in (('"S', '"S', "\n", "COPY 7"),
                                     (r"'x\'", r"'x\'", "\r\n", "LAYER S 7"),
                                     ("X::", "X", "\n", "(7) OR 8"),
                                     ('"S"::', '"S"', "\n", "X = COPY 7"),
                                     ("S::", "S", " ", "8 AND 9"),
                                     ("(X)", "(", " ", "COPY 7"),
                                     ("(q = COPY 7)", "(", " ", "8 AREA < 2"),
                                     (", X", ",", "\n", "7 WITH WIDTH > 2")):
            with self.subTest(bad=bad, tail=tail):
                row = HEAD + " f " + bad
                src = row + gap + tail
                start = len(row) - len(bad)
                self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
                tree, warnings = parse_with_diagnostics(src)
                warning, = warnings
                self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                 ("parser.parse_error", start, start + len(site)))
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                     [("ErrorNode", (0, len(row))),
                                      (type(kept).__name__, (len(row + gap), len(src)))])
