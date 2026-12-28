"""Typed placement headers, transformation fields and statement boundaries."""

import json
import os
import re

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "LAYOUT PLACE CELL"
INVALID = "semantic.directive.invalid_value"


class LayoutPlaceTests(CrossParserChecks):
    def test_database_formats_and_empty_top(self):
        for database in ("", "GDSII", "GDS", "GDS2", "OASIS"):
            with self.subTest(database=database):
                src = f'{HEAD} "My Db.gds" {database.lower()} "Mixed Top" empty'
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                path, *formats, top, empty = node.arguments
                self.assertIsInstance(path, ast.StringLiteral)
                self.assertEqual(path.value, "My Db.gds")
                self.assertIsInstance(top, ast.StringLiteral)
                self.assertEqual(top.value, "Mixed Top")
                self.assertEqual(len(formats), int(bool(database)))
                for option in [*formats, empty]:
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.arguments, [])
                    self.assertEqual(option.kind, option.source_text.upper())
                self.assertEqual(empty.kind, "EMPTY")

    def test_wrapped_fields_and_signed_coordinates(self):
        src = (HEAD + " ./Mixed/Build.gds\nGDS2\nPREC\n0.25\nChipTop\n"
               "CellOne\n1.25\n-45.5\n1\n-2.5\n+4 // next instance\n"
               '"Cell Two" +2 0 0 10 -6.75')
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        path, database, precision, top, *records = node.arguments
        self.assertIsInstance(path, ast.TraceName)
        self.assertEqual(path.name, "./Mixed/Build.gds")
        self.assertEqual(database.kind, "GDS2")
        self.assertIsInstance(precision, ast.GeometryOption)
        self.assertEqual((precision.kind, precision.source_text), ("PREC", "PREC\n0.25"))
        value, = precision.arguments
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual((value.value, value.source_text), (0.25, "0.25"))
        self.assertEqual(top.name, "ChipTop")
        self.assertEqual(len(records), 12)
        self.assertEqual(records[0].name, "CellOne")
        self.assertEqual(records[6].value, "Cell Two")
        for base, expected in ((0, [1.25, -45.5, 1, -2.5, 4]), (6, [2, 0, 0, 10, -6.75])):
            values = records[base+1:base+6]
            self.assertTrue(all(isinstance(v, ast.NumberLiteral) for v in values))
            self.assertEqual([v.value for v in values], expected)
        fields = [w for w in re.finditer(r'//[^\n]*|"[^"]*"|\S+', src) if not w[0].startswith("//")]
        for field, word in zip((path, database, value, top, *records), fields[3:5]+fields[6:], strict=True):
            self.assertEqual((field.start_offset, field.end_offset), word.span())
        self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))

    def test_variable_fields_and_environment_names(self):
        src = ("#USING ENV LAYOUT PLACE CELL\n"
               "VARIABLE zoom 0.75\nVARIABLE angle 45\nVARIABLE dx -4\nVARIABLE dy 3\n"
               + HEAD + " $OUT/Scene.oas OASIS $Root $Child zoom angle 0 dx dy")
        tree, _ = self.trees(src)
        self.check(src)
        path, _, top, child, mag, angle, reflection, x, y = tree.statements[-1].arguments
        self.assertEqual([n.name for n in (path, top, child)], ["$OUT/Scene.oas", "$Root", "$Child"])
        self.assertIsInstance(reflection, ast.NumberLiteral)
        fields = [mag, angle, x, y]
        self.assertTrue(all(isinstance(f, ast.LayerRef) for f in fields))
        self.assertEqual([f.name for f in fields], ["ZOOM", "ANGLE", "DX", "DY"])

    def test_domain_checks_at_field_sites(self):
        for tail, site in (('"" Root EMPTY', '""'), ('Db.gds "" EMPTY', '""'),
                           ('Db.gds Root "" 1 0 0 0 0', '""'),
                           ("Db.gds PREC 0 Root EMPTY", "0"), ("Db.gds PREC -1 Root EMPTY", "-1"),
                           ("Db.gds Root Tile -0.25 90 1 5 4", "-0.25"),
                           ("Db.gds Root\nTile -1 0 0 3 4", "-1"),
                           ("Db.gds Root Tile 1 0 2 3 4", "2"),
                           ("Db.gds Root Tile 1 0 0.5 3 4", "0.5")):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, INVALID, site)

    def test_magnification_variable_in_second_record(self):
        src = ("VARIABLE gain 0\n" + HEAD + " Db.gds GDS PREC 50 Top\n"
               "First 1 0 0 0 0\nSecond gain 30 1 1 2")
        self.trees(src)
        self.check(src, INVALID, "gain")

    def test_reflection_requires_an_integer_literal_in_each_record(self):
        prefix = ("LAYOUT PATH assembly.gds parts.gds\n"
                  "LAYOUT PRIMARY Assembly\nLAYOUT SYSTEM GDSII\n"
                  + HEAD + " assembly.gds GDS Assembly\n"
                  "West 1.0 0.0 0 -12.5 0\nEast 0.75 180 ")
        valid = ("1", "+1", "-0", "01")
        for flag in (*valid, "-1", "0.0", "1.0", "1e0", "0.99999999999999999"):
            with self.subTest(flag=flag):
                src = prefix + flag + " 12.5 -4\nPRECISION 1000"
                tree, _ = self.trees(src)
                placement, following = tree.statements[-2:]
                self.assertEqual(placement.arguments[-3].source_text, flag)
                self.assertEqual(following.keywords, ["PRECISION"])
                if flag in valid:
                    self.check(src)
                else:
                    self.check(src, INVALID, flag)

    def test_diagnostics_once_per_bad_constant(self):
        src = HEAD + " Chip.gds GDS PREC -5 Top\nA1 -4 90 0 0 0\nA2 1 0 7 10 20"
        self.trees(src)
        expected = [(INVALID, "error", src.index(site), src.index(site)+len(site))
                    for site in ("-5", "-4", "7")]
        self.check_diagnostics(src, expected)

    def test_following_statements_are_not_placements(self):
        for body in ("EMPTY", "Tile 1 90 1 -3 2"):
            for following in ("LAYOUT PRIMARY Top", "Keep = COPY M1", "RuleA { COPY M1 }", "M1 AND M2"):
                with self.subTest(body=body, following=following):
                    source = HEAD + " Db.gds Top " + body
                    tree, _ = self.trees(source + "\n" + following)
                    placement, kept = tree.statements
                    self.assertEqual(placement.source_text, source)
                    self.assertEqual(kept.source_text, following)

    def test_bad_placement_preserves_next_definition(self):
        for tail in ("", "Db.gds", "Db.gds GDS", "Db.gds PREC", "Db.gds PREC var Top EMPTY",
                     "Db.gds GDS GDS2 Top EMPTY", "Db.gds PREC 2 OASIS Top EMPTY", "Db.gds Root",
                     "Db.gds Root Tile 1 90 0 3", "Db.gds Root Tile 1 0 flag 1 2",
                     "Db.gds Root Tile 1 0 0 (-2) 4", "Db.gds Root EMPTY Tile 1 0 0 1 2",
                     "Db.gds Root Tile 1 0 0 1 2 EMPTY", "Db.gds Top A1 1 0 0 2 3\nA2 1 0 0 4"):
            with self.subTest(tail=tail):
                src = (HEAD + " " + tail).rstrip() + "\nKeep = COPY M1"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree = parse(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(kept.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_coordinate_keeps_numeric_infix_operation(self):
        src = HEAD + " Db.gds Top\nTile 1 0 0 -2\n1 AND M2"
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree = parse(src)
        error, operation = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(operation.source_text, "1 AND M2")
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
