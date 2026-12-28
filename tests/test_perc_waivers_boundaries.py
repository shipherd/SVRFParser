"""Single-field waiver syntax and ownership of adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PATH = "PERC WAIVER PATH"
COMMENT = "PERC WAIVER COMMENT"
FILE = PATH + " a.db"
OPTION = "ABORT UNWAIVABLE"


class PercWaiverBoundaries(CrossParserChecks):
    def test_following_operation_owns_its_left_operand(self):
        for waiver, following in (
            (FILE, "ABORT AREA > 1"),
            (FILE + " " + OPTION, "a::b PERIMETER > 2"),
            (COMMENT + ' "ok"', '"a" LENGTH < 3'),
            (FILE, "(a AND b) OR c"),
            (COMMENT + ' "ok"', "(a) AREA > 2"),
            (FILE, "a COPY"),
            (FILE, "a SIZE BY 2"),
            (COMMENT + ' "ok"', 'a NET "b"'),
        ):
            for gap in (" ", "\n"):
                with self.subTest(waiver=waiver, following=following, gap=gap):
                    tree, _ = self.trees(waiver + gap + following)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (waiver, following))

    def test_complete_prefix_operation_does_not_take_a_required_field(self):
        for waiver in (PATH + ' "a.db"', FILE + " " + OPTION, COMMENT + ' "ok"'):
            with self.subTest(waiver=waiver):
                tree, _ = self.trees(waiver + " AND a b")
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), (waiver, "AND a b"))
        for word in OPTION.split():
            self.check(PATH + " " + word + " AND a b", "validation.parse_error", word)

    def test_quoted_punctuation_is_one_field(self):
        for head in (PATH, COMMENT):
            src = head + ' "a*, b?"'
            tree, _ = self.trees(src)
            field, = tree.statements[0].arguments
            self.assertEqual(field.value, "a*, b?")
            self.check(src)

    def test_invalid_field_stops_before_next_statement(self):
        for bad, site, following in (
            (PATH + ' "open', '"open', "LAYER a 1"),
            (COMMENT + ' "open', '"open', "LAYER a 1"),
            (FILE + ", b.db", ",", "LAYER a 1"),
            (COMMENT + ' ("a"\n"b")', "(", "LAYER a 1"),
            (PATH + ' [ "a*"\n"b?" ]', "[", "LAYER a 1"),
            (COMMENT + ' "a" "b"\n"c"', '"b"', "(a) AND b"),
            (FILE + " " + OPTION + "\nABORT\nUNWAIVABLE", "ABORT", "a::b AREA > 2"),
            (FILE + " " + OPTION + " ABORT UNWAIVABLE", "ABORT", "AND a b"),
            (FILE + " " + OPTION + " abort unwaivable\n" + OPTION, "abort", "LAYER a 1"),
            (FILE + " ABORT", "UNWAIVABLE", "UNWAIVABLE LENGTH < 3"),
        ):
            with self.subTest(bad=bad, following=following):
                src = bad + "\n" + following
                self.check(src, "validation.parse_error", site)
                tree, diagnostics = parse_with_diagnostics(src)
                issue, = diagnostics
                pos = src.rindex(site)
                self.assertEqual((issue.start_offset, issue.end_offset), (pos, pos + len(site)))
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (bad, following))
                if os.getenv("SVRF_NATIVE_EXE"):
                    native = json.loads(self.native(src, "--ast", "--spans"))
                    error, kept_native = native["statements"]
                    self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                    self.assertEqual((kept_native["type"], offsets(kept_native)),
                                     (type(kept).__name__, (len(bad) + 1, len(src))))
