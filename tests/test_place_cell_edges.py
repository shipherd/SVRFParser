"""Field ownership in repeated LAYOUT PLACE CELL records."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "LAYOUT PLACE CELL"
TOP = HEAD + " Db7 Root7"
RECORD = TOP + " Tile7 1 0 0"


class PlaceCellEdgeTests(CrossParserChecks):
    def test_qualified_fields_in_repeated_placements(self):
        src = ("VARIABLE Scale7::v 2\nVARIABLE Offset7::x -3\n"
               + HEAD + " PREC::Db7 OASIS PREC 5 EMPTY::Root7\n"
               "Tile7 1 0 0 4 -5\nLAYOUT::Tile8 Scale7::v Offset7::x 1\n"
               "Offset7::x Scale7::v LAYOUT PRIMARY Root7")
        tree, _ = self.trees(src)
        self.check(src)
        placement, following = tree.statements[-2:]
        args = placement.arguments
        self.assertEqual([args[i].name for i in (0, 3, 10)], ["PREC::Db7", "EMPTY::Root7", "LAYOUT::Tile8"])
        for i, name in ((11, "Scale7::v"), (12, "Offset7::x"), (14, "Offset7::x"), (15, "Scale7::v")):
            self.assertIsInstance(args[i], ast.LayerRef)
            self.assertEqual((args[i].name, args[i].source_text), (name.upper(), name))
        self.assertEqual(following.keywords, ["LAYOUT", "PRIMARY"])

    def test_operations_after_last_field(self):
        for prefix in (TOP + " EMPTY", RECORD + " -3 4", RECORD + " 3\ndy7"):
            for following in ("AND 1 2", "(1 OR 2) AND 3", "1 AREA > 2"):
                with self.subTest(prefix=prefix, following=following):
                    tree, _ = self.trees(prefix + " " + following)
                    self.assertEqual([s.source_text for s in tree.statements], [prefix, following])

    def test_bad_coordinates_preserve_same_line_statement(self):
        for tail, following in (("", "COPY 1"), (" 4", "17 AND 19"), (" 4 -", "17 AND 19"),
                                (" 4", "Mask7 AREA > 2"), (" 4", "LAYER Mask7 1"),
                                (" 4 (-5)", "VARIABLE dy7 2")):
            with self.subTest(tail=tail, following=following):
                src = RECORD + tail + " " + following
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree = parse(src)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(error.source_text, RECORD + tail)
                self.assertNotIsInstance(kept, ast.ErrorNode)
                self.assertEqual(kept.source_text, following)
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_extra_coordinate_does_not_register_output(self):
        for prefix in (TOP + " EMPTY", RECORD + " 3 -4"):
            for sign in ("+", "-"):
                with self.subTest(prefix=prefix, sign=sign):
                    bad = prefix + " " + sign + "5"
                    src = bad + "\n" + TOP + " EMPTY"
                    self.check_diagnostics(src, [
                        ("semantic.error_node", "error", 0, len(bad)),
                        ("parser.parse_error", "warning", len(prefix)+1, len(prefix)+2),
                    ], strict=False)
