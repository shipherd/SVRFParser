"""Fieldsolver operand roles, validation, and statement ownership."""

import json
import os
import re

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BOUNDARY = "PEX FIELDSOLVER BOUNDARY"
SPACING = "PEX FIELDSOLVER ENDCAP SPACING"
ENVIRONMENT = "PEX FIELDSOLVER ENVIRONMENT"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class FieldsolverTests(CrossParserChecks):
    def test_boundary_choices_and_wrapped_coordinates(self):
        for axis, mode, tail in (("x", "Periodic", []), ("Y", "reflective", []),
                                 ("y", "PERIODIC", ["by_extent", "-8.5", "-2"]),
                                 ("X", "REFLECTIVE", ["By_Enclosure", "3.75", "0.25"])):
            with self.subTest(axis=axis, mode=mode):
                src = " // wrap\r\n  ".join(["pex", "FieldSolver", "boundary", axis, mode, *tail])
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (BOUNDARY.split(), src))
                direction, condition, *location = node.arguments
                for flag, spelling in ((direction, axis), (condition, mode)):
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments, flag.source_text),
                                     (spelling.upper(), [], spelling))
                self.assertEqual(len(location), int(bool(tail)))
                if tail:
                    option, = location
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, tail[0].upper())
                    self.assertEqual((option.start_offset, option.end_offset), (src.index(tail[0]), len(src)))
                    for field, raw in zip(option.arguments, tail[1:], strict=True):
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual((field.value, field.source_text), (float(raw), raw))

    def test_numeric_fields(self):
        src = ("VARIABLE lowLimit -6\nVARIABLE highLimit 3.5\n"
               + BOUNDARY + " X PERIODIC\nBY_EXTENT lowLimit highLimit\n"
               + SPACING + "\n0.0125\n" + SPACING + " (highLimit / 2)")
        tree, _ = self.trees(src)
        self.check(src)
        boundary, spacing, calculated = tree.statements[-3:]
        pair = boundary.arguments[2].arguments
        self.assertTrue(all(isinstance(field, ast.LayerRef) for field in pair))
        self.assertEqual([field.name for field in pair], ["LOWLIMIT", "HIGHLIMIT"])
        self.assertEqual(spacing.keywords, SPACING.split())
        width, = spacing.arguments
        self.assertIsInstance(width, ast.NumberLiteral)
        self.assertEqual((width.value, width.source_text), (0.0125, "0.0125"))
        self.assertIsInstance(calculated.arguments[0], ast.BinaryOp)

    def test_qualified_scalar_names_are_not_options(self):
        src = (BOUNDARY + " X PERIODIC BY_EXTENT\nX::first BY_ENCLOSURE::last\n"
               + SPACING + "\nPEX::gap")
        tree, _ = self.trees(src)
        boundary, spacing = tree.statements
        fields = boundary.arguments[2].arguments + spacing.arguments
        self.assertEqual([f.name for f in fields], ["X::FIRST", "BY_ENCLOSURE::LAST", "PEX::GAP"])
        self.assertEqual([f.source_text for f in fields], ["X::first", "BY_ENCLOSURE::last", "PEX::gap"])

    def test_environment_settings_preserve_case_whitespace_and_order(self):
        src = (ENVIRONMENT + '\n "Batch_Count = -12" /* split */ "Mode=MiX.ed"\n'
               ' "_Enable2=+1" "Mode=Other"')
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual((node.keywords, node.source_text), (ENVIRONMENT.split(), src))
        for field, match in zip(node.arguments, re.finditer(r'"([^"]*)"', src), strict=True):
            self.assertIsInstance(field, ast.StringLiteral)
            self.assertEqual((field.value, field.source_text), (match[1], match[0]))
            self.assertEqual((field.start_offset, field.end_offset), match.span())

    def test_invalid_quoted_settings_are_located(self):
        for setting in ("", "Missing", "=4", "NoValue=", "A=B=C", "A B=3", "Count=2.5",
                        "Mode=two words", "A=+"):
            with self.subTest(setting=setting):
                site = '"' + setting + '"'
                src = ENVIRONMENT + ' "Keep=1"\n' + site + ' "Next=OK"'
                self.trees(src)
                self.check(src, INVALID, site)

    def test_scalar_diagnostics(self):
        prefix = BOUNDARY + " Y REFLECTIVE BY_EXTENT "
        self.check(prefix + "-2 -4", INVALID, "-4")
        self.check("VARIABLE lower 9\n" + prefix + "lower 7", INVALID, "7")
        self.check(prefix + "0 unknownLimit", "semantic.reference.scalar_undefined", "unknownLimit")
        self.check(SPACING + " unknownGap", "semantic.reference.scalar_undefined", "unknownGap")
        self.check(BOUNDARY + " X PERIODIC BY_ENCLOSURE 4 1")
        for start in (SPACING + " ", prefix + "0 ", BOUNDARY + " Y PERIODIC BY_ENCLOSURE 1 "):
            self.check(start + "(4 / 0)", "semantic.numeric.domain", "(4 / 0)")

    def test_same_axis_cell_array_conflict(self):
        boundary = BOUNDARY + " X REFLECTIVE"
        array = "PEX FIELDSOLVER CELL_ARRAY X PERIODIC"
        for src in (array + "\n" + boundary, boundary + "\n" + array):
            with self.subTest(order=src.startswith(array)):
                self.trees(src)
                pos = src.index(boundary) + len(BOUNDARY) + 1
                self.check_diagnostics(src, [("semantic.directive.argument_shape", "error", pos, pos+1)])
        self.check(array + "\n" + BOUNDARY + " Y PERIODIC")
        self.check("#IFDEF CHOICE\n" + array + "\n#ELSE\n" + boundary + "\n#ENDIF")

    def test_adjacent_statements(self):
        for row, following in (
            (BOUNDARY + " X REFLECTIVE", "BY_EXTENT = COPY M"),
            (BOUNDARY + " X PERIODIC", "BY_ENCLOSURE::item { COPY M }"),
            (BOUNDARY + " Y PERIODIC BY_EXTENT 0 8", "M AND M"),
            (SPACING + " 0.25", "X::left = COPY M"),
            (SPACING + " 0", ENVIRONMENT + ' "Gain=4"'),
            (ENVIRONMENT + ' "One=on"', '"Check" { COPY M }'),
            (ENVIRONMENT + ' "One=on" "Two=2"', '"Alias" = COPY M'),
        ):
            for gap in (" ", " // end\r\n"):
                with self.subTest(row=row, following=following, gap=gap):
                    src = "LAYER M 1\n" + row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements[1:]
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual(second.start_offset - first.end_offset, len(gap))

    def test_missing_misordered_repeated_and_extra_fields(self):
        for src, site in (
            (BOUNDARY, ""), (BOUNDARY + " Y", ""), (BOUNDARY + " Z PERIODIC", "Z"),
            (BOUNDARY + " X Y PERIODIC", "Y"), (BOUNDARY + " X BY_EXTENT 1 2", "BY_EXTENT"),
            (BOUNDARY + " X PERIODIC REFLECTIVE", "REFLECTIVE"),
            (BOUNDARY + " Y REFLECTIVE\nREFLECTIVE", "REFLECTIVE"),
            (BOUNDARY + " Y REFLECTIVE BY_EXTENT", ""),
            (BOUNDARY + " X PERIODIC BY_ENCLOSURE -1", ""),
            (BOUNDARY + ' X PERIODIC BY_EXTENT 1 "bad"', '"bad"'),
            (BOUNDARY + " Y PERIODIC BY_EXTENT 0 1\nBY_ENCLOSURE 2 3", "BY_ENCLOSURE"),
            (BOUNDARY + " X PERIODIC BY_EXTENT 0 1 BY_EXTENT 1 2", "BY_EXTENT"),
            (BOUNDARY + " X PERIODIC BY_ENCLOSURE 2 3 4", "4"),
            (SPACING, ""), (SPACING + ' "two"', '"two"'), (SPACING + " 1 2", "2"),
            (ENVIRONMENT, ""), (ENVIRONMENT + " Count=1", "Count"),
            (ENVIRONMENT + ' "Flag=1"\n3', "3"), (ENVIRONMENT + ' "Flag=1', '"Flag=1'),
        ):
            with self.subTest(src=src):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check(src, SYNTAX, site)

    def test_recovery_preserves_next_statement(self):
        for bad, following, site in (
            (BOUNDARY + " X", "Keep = COPY M", "Keep"),
            (BOUNDARY + " X PERIODIC BY_EXTENT\n0", "RuleA { COPY M }", "RuleA"),
            (BOUNDARY + " Y PERIODIC BY_EXTENT 1 2\nBY_ENCLOSURE\n4\n5", "LAYER Keep 3", "BY_ENCLOSURE"),
            (BOUNDARY + " X PERIODIC BY_EXTENT 1 -", "Keep = COPY M", "-"),
            (SPACING, "1 AND M", "1"),
            (SPACING + " (1 +", "Keep = COPY M", "("),
            (SPACING + " 2 3", "Keep = COPY M", "3"),
            (ENVIRONMENT, '"Check" { COPY M }', '"Check"'),
            (ENVIRONMENT + ' "A=2" 0', "Keep = COPY M", "0"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + following
                    self.check(src, SYNTAX, site)
                    tree, warnings = parse_with_diagnostics(src)
                    warning, = warnings
                    start = src.index(site)
                    self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                     ("parser.parse_error", start, start+len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, kept = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad+gap), len(src)))

    def test_dangling_qualifier_does_not_claim_wrapped_assignment(self):
        for bad in (BOUNDARY + " Y PERIODIC BY_EXTENT::", SPACING + " Process::"):
            with self.subTest(bad=bad):
                src = bad + "\nKeep = COPY M"
                self.check(src, SYNTAX, "::")
                tree, _ = parse_with_diagnostics(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.name), (bad, "KEEP"))
