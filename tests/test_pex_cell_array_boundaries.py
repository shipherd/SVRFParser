"""Coordinate checks and statement boundaries for fieldsolver arrays."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX FIELDSOLVER CELL_ARRAY "
GROUND = HEAD + "Z NEGATIVE GROUND "
EXTENT = HEAD + "X PERIODIC BY_EXTENT "
ENCLOSURE = HEAD + "Y REFLECTIVE BY_ENCLOSURE "
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class CellArrayBoundaryTests(CrossParserChecks):
    def test_finite_coordinates(self):
        for prefix, value, suffix in (
            (GROUND, "1e999", " POSITIVE GROUND 6"),
            (GROUND + "-3 POSITIVE GROUND ", "(1e300 * 1e300)", ""),
            (EXTENT, "-1e999", " 0"),
            (EXTENT + "0 ", "(2 ^ -2000)", ""),
            (ENCLOSURE + "1 ", "EXP(2000)", ""),
        ):
            with self.subTest(prefix=prefix, value=value):
                self.check(prefix + value + suffix, INVALID, value)
        self.check(EXTENT + "MIN(3, 4) -2", INVALID, "-2")
        self.check(GROUND + "MAX(3, 4) POSITIVE GROUND 4", INVALID, "4")
        self.check(GROUND + "2\n+ 3 POSITIVE GROUND 5", INVALID, "5")
        self.check(ENCLOSURE + "3 -2")

    def test_qualified_names_in_calls_and_continuations(self):
        for src in (EXTENT + 'ABS(X::"Lo") MAX(Ground::"Hi", 3)',
                    ENCLOSURE + '1 -ABS(Positive::"Gap")',
                    GROUND + '2\n+ NEGATIVE::"Offset"'):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src)

    def test_malformed_coordinates(self):
        for prefix, field, site in (
            (EXTENT, "ABS(POSITIVE) 2", "ABS"),
            (ENCLOSURE + "1 ", 'MAX(2, "3")', "MAX"),
            (GROUND, '2\n+ "3"', "2"),
            (GROUND, 'Gap::"unfinished', '"unfinished'),
            (EXTENT + "1 ", 'Gap::"unfinished', '"unfinished'),
        ):
            with self.subTest(prefix=prefix, field=field):
                self.check(prefix + field, SYNTAX, site)

    def test_adjacent_operations(self):
        for row, following in (
            (HEAD + "X PERIODIC", "AND 1 2"),
            (GROUND + "3", "AND 1 2"),
            (EXTENT + "1 (2)", "AND 1 2"),
            (HEAD + "X PERIODIC", "BY_EXTENT AREA > 3"),
            (ENCLOSURE + "0 2", "(1) LENGTH > 2"),
            (GROUND + "3", "1 WITH WIDTH > 2"),
            (GROUND + "3", '1 NET "pin"'),
            (EXTENT + "0 2", "1 COPY"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(row=row, following=following, gap=gap):
                    tree, _ = self.trees(row + gap + following)
                    self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_recovery_preserves_following_statement(self):
        for bad, following, site in (
            (GROUND + "2\n+", "Keep = COPY 1", "2"),
            (GROUND + "(1 AND 2)", "Keep = COPY 1", "("),
            (GROUND + "-Gap::", "Keep = COPY 1", "-"),
            (GROUND + "$Gap::", "Keep = COPY 1", "$"),
            (EXTENT + "0 3::", "Keep = COPY 1", "::"),
            (EXTENT + "0 ABS(1 + )", "1 AREA > 3", ")"),
            (EXTENT + "0", "1 AREA > 3", "1"),
            (GROUND.rstrip(), "1 WITH WIDTH < 3", "1"),
        ):
            with self.subTest(bad=bad, following=following):
                src = bad + "\n" + following
                self.check(src, SYNTAX, site)
                tree, warnings = parse_with_diagnostics(src)
                self.assertEqual(len(warnings), 1)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, following))
                if os.getenv("SVRF_NATIVE_EXE"):
                    native = json.loads(self.native(src, "--ast", "--spans"))
                    error, kept = native["statements"]
                    self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                    self.assertEqual(offsets(kept), (len(bad)+1, len(src)))
