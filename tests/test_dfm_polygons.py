import json
import os
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


OP = "DFM CREATE LAYER POLYGONS"
TRI = "3 0 0 7 0 2 5"


class DfmPolygonsTests(CrossParserChecks):
    def test_records_spans_and_format(self):
        first = '3 (-2.5) 0 4 0 1\n6 NeT 12 Cell "Block A"'
        second = "4 9 1 12 1 12 4 9 4 net 17 cell TileB"
        group = "[\n " + first + "\n // next record\n " + second + "\n]"
        body = "dfm Create Layer Polygons nodal ORDERED " + group
        tree, _ = self.trees("Parts = " + body)
        op = tree.statements[0].expression
        self.assertEqual((op.op, op.source_text, op.operands, op.constraints), (OP, body, [], []))
        nodal, ordered, block = op.modifiers
        for flag, kind, spelling in ((nodal, "NODAL", "nodal"), (ordered, "ORDERED", "ORDERED")):
            self.assertIsInstance(flag, ast.GeometryOption)
            self.assertEqual((flag.kind, flag.arguments, flag.source_text), (kind, [], spelling))
        self.assertIsInstance(block, ast.BracketExpr)
        self.assertEqual(block.source_text, group)
        a, b = block.items
        self.assertEqual([a.source_text, b.source_text], [first, second])
        self.assertIsInstance(a, ast.TransitionClause)
        self.assertIsNone(a.kind)
        self.assertEqual([x.value for x in a.arguments[:-2]], [3, -2.5, 0, 4, 0, 1, 6])
        self.assertEqual([x.source_text for x in a.arguments[:-2]], ["3", "(-2.5)", "0", "4", "0", "1", "6"])
        for row, net, cell, name in ((a, "NeT 12", 'Cell "Block A"', "Block A"),
                                     (b, "net 17", "cell TileB", "TileB")):
            number, parent = row.arguments[-2:]
            self.assertEqual((number.kind, number.source_text), ("NET", net))
            self.assertEqual((parent.kind, parent.source_text), ("CELL", cell))
            self.assertIsInstance(number.arguments[0], ast.NumberLiteral)
            self.assertEqual(number.arguments[0].source_text, net.split()[1])
            self.assertIsInstance(parent.arguments[0], ast.StringLiteral)
            self.assertEqual((parent.arguments[0].value, parent.arguments[0].source_text), (name, cell[5:]))
        self.assertEqual(SvrfPrinter().emit(tree).strip(), "PARTS = " + OP +
                         ' NODAL ORDERED [3 (-2.5) 0 4 0 1 6 NET 12 CELL "Block A"'
                         ' 4 9 1 12 1 12 4 9 4 NET 17 CELL "TileB"]')

    def test_wrapping_and_optional_fields(self):
        for flags, row in (("", TRI), ("ORDERED", TRI + " CELL Top::Child"),
                           ("NODAL", TRI + " NET 2"), ("NODAL ORDERED", TRI + " NET 3 CELL Tile")):
            with self.subTest(flags=flags):
                body = "\r\n // wrap\r\n ".join((OP + " " + flags + " [ " + row + " ]").split())
                tree, _ = self.trees("Pieces = " + body)
                op = tree.statements[0].expression
                self.assertEqual((op.op, op.source_text), (OP, body))
                self.assertEqual([m.kind for m in op.modifiers[:-1]], flags.split())
                record, = op.modifiers[-1].items
                self.assertEqual([v.value for v in record.arguments[:7]], [3, 0, 0, 7, 0, 2, 5])

    def test_scalar_coordinates_and_multiple_records(self):
        body = OP + " [3 0 0 spanX 0 0 (spanX + 1) " + TRI + "]"
        tree, _ = self.trees("Parts = " + body)
        a, b = tree.statements[0].expression.modifiers[0].items
        self.assertIsInstance(a.arguments[3], ast.LayerRef)
        self.assertEqual(a.arguments[3].name, "SPANX")
        self.assertIsInstance(a.arguments[-1], ast.BinaryOp)
        self.assertEqual((a.arguments[-1].source_text, b.source_text), ("(spanX + 1)", TRI))

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
    def test_nested_coordinate_expressions(self):
        prefix = "VARIABLE spanX 4\nParts = " + OP + " [3 0 0 "
        suffix = " 0 2 5]"
        src = prefix + "(2 * SQRT(spanX + 5))" + suffix
        self.trees(src)
        self.check_diagnostics(src, [], strict=True)

        for expr in ("(2 + (A OR B))", "((COPY A) * 2)", "(1 + (2 > 0))",
                     "(SQRT(1 + (A OR B)))", "(2 + (EXT A < 1))"):
            with self.subTest(expr=expr):
                src = prefix + expr + suffix
                self.check_diagnostics(src, [
                    ("validation.parse_error", "error", len(prefix), len(prefix) + 1)
                ], strict=True)

    def test_boundaries(self):
        body = OP + " [" + TRI + "]"
        tree, _ = self.trees("R { " + body + " OR Wire\n" + body + "\nORDERED OR Wire\nNET = Wire }")
        union, single, other, assignment = tree.statements[0].body
        self.assertEqual((union.left.source_text, single.source_text), (body, body))
        self.assertEqual((other.left.name, assignment.name), ("ORDERED", "NET"))

    def test_bad_lists_and_options_recover(self):
        invalid = ("", "NODAL", "[]", TRI, "[", "[" + TRI, "[" + TRI + "] [" + TRI + "]",
                   "NODAL NODAL [" + TRI + " NET 1]", "ORDERED ORDERED [" + TRI + "]",
                   "ORDERED NODAL [" + TRI + " NET 1]", "[" + TRI + "] ORDERED",
                   "[0]", "[2 0 0 2 1]", "[3.0 0 0 2 1 4 5]", "[n 0 0 2 1 4 5]",
                   "[999999999999999999999999 1 2]", "[3 0 0 1 1 2]", "[" + TRI + " 1]",
                   '[3 0 0 "x" 0 2 1]', "[3 0 0 -1 0 2 1]", "[3 0 (1 2) 0 2 1 0]",
                   "[3 0 0 COPY Wire 0 2 1]", "[3 0 0 (1 > 0) 0 2 1]", "[3 0 0 (A OR B) 0 2 1]",
                   "[" + TRI + "] > 1", "[" + TRI + "] + 1",
                   "[" + TRI + " NET 3]", "[" + TRI + " CELL]", "[" + TRI + ' CELL ""]',
                   "[" + TRI + " CELL A CELL B]", "[key = 2]", "[3 0 0\n2 1\n]",
                   "NODAL\n[" + TRI + "\nNET\n0\n" + TRI + "\nNET 2\n]",
                   *("NODAL [" + TRI + " " + tail + "]" for tail in
                     ("", "NET", "NET 0", "NET -1", "NET 1.5", "NET var", "NET 1 NET 2",
                      "CELL Top NET 1", "NET 1 " + TRI, TRI + " NET 2")))
        for tail in invalid:
            with self.subTest(tail=tail):
                self.check_recovery(tail, "Keep = Wire")

    def check_recovery(self, tail, following):
        src = "Bad = " + OP + " " + tail + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, kept = tree.statements
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual(kept.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            error, after = json.loads(self.native(src, "--ast"))["statements"]
            self.assertEqual(error["type"], "ErrorNode")
            self.assertEqual(after, kept.to_dict(False))

    def test_incomplete_command_preserves_next_statement(self):
        for tail, following in (("", "NODAL OR Wire"), ("NODAL", "ORDERED OR Wire"),
                                ("[" + TRI, "NET = Wire"), ("[" + TRI + " CELL", "CELL { COPY Wire }"),
                                ("NODAL [" + TRI + "\nNET 3", "Keep = Wire"),
                                ("[3 1 2", "Wire OR Other"), ("[3 1 2", "COPY Wire")):
            with self.subTest(tail=tail, following=following):
                self.check_recovery(tail, following)
