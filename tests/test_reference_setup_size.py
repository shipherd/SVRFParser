"""Check complete setup programs from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceSetupSize(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={"STAMP", "LVS USE CAREFUL AND", "OFFGRID"}))

    def listing(self, title, index):
        src = self.pages[title][index - 1]
        # Mask comments without shifting the source positions of later rows.
        code = re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), src, flags=re.S)
        word = re.compile(r"\S+")
        rows = [list(word.finditer(code, *line.span()))
                for line in re.finditer(r"[^\r\n]+", code) if line[0].strip()]
        tree, _ = self.trees(src)
        for stmt, row in zip(tree.statements, rows, strict=True):
            self.assertEqual((stmt.start_offset, stmt.end_offset), (row[0].start(), row[-1].end()))
        return src, tree.statements, rows

    def layer(self, node, token):
        self.assertIsInstance(node, ast.LayerRef)
        self.assertEqual(node.name, token[0].upper())
        self.assertEqual((node.start_offset, node.end_offset), token.span())

    def number(self, node, token):
        self.assertIsInstance(node, ast.NumberLiteral)
        self.assertEqual(node.value, float(token[0]))
        self.assertEqual((node.start_offset, node.end_offset), token.span())

    def assignment(self, stmt, row, kind, op):
        self.assertIsInstance(stmt, ast.LayerAssignment)
        self.assertEqual(row[1][0], "=")
        self.assertEqual(stmt.name, row[0][0].upper())
        expr = stmt.expression
        self.assertIsInstance(expr, kind)
        self.assertEqual(expr.op, op)
        self.assertEqual((expr.start_offset, expr.end_offset), (row[2].start(), row[-1].end()))
        return expr

    def binary(self, stmt, row, op):
        self.assertEqual([w[0].upper() for w in row[3:-1]], op.split())
        expr = self.assignment(stmt, row, ast.BinaryOp, op)
        self.layer(expr.left, row[2])
        self.layer(expr.right, row[-1])

    def check_inputs(self, src, *uses, connected=None):
        expected = [("semantic.reference.undefined", "error", *word.span()) for word in uses]
        if connected is not None:
            expected.append(("semantic.connect.unknown_layer", "error", *connected.span()))
        self.check_diagnostics(src, expected, strict=True)
        names = dict.fromkeys(word[0].upper() for word in uses)
        declarations = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
        self.check_diagnostics(declarations + src, [], strict=True)

    def check_stamp(self, index, op):
        src, statements, rows = self.listing("STAMP", index)
        connected = None
        if index == 3:
            connection, *statements = statements
            (head, connected), *rows = rows
            self.assertEqual(head[0].upper(), "CONNECT")
            self.assertIsInstance(connection, ast.Connect)
            self.assertEqual(connection.layers, [connected[0].upper()])
            self.assertEqual((connection.soft, connection.abut_also, connection.via_layer,
                              connection.link_name), (False, False, None, None))
            self.layer(connection.layer_site(0), connected)
            self.assertEqual(connected[0].upper(), rows[0][3][0].upper())

        first, second, final = rows
        for stmt, row in zip(statements[:2], (first, second), strict=True):
            _, _, head, layer, by, amount = row
            self.assertEqual((head[0].upper(), by[0].upper()), ("SIZE", "BY"))
            expr = self.assignment(stmt, row, ast.DRCOp, "SIZE")
            self.assertEqual(expr.constraints, [])
            operand, = expr.operands
            self.layer(operand, layer)
            (key, value), = expr.modifiers
            self.assertEqual(key, "BY")
            self.number(value, amount)
        self.assertLess(float(first[-1][0]), 0)
        self.assertEqual(float(second[-1][0]), -float(first[-1][0]))
        self.assertEqual(second[3][0].upper(), first[0][0].upper())
        self.binary(statements[-1], final, op)
        self.assertEqual(final[2][0].upper(), first[3][0].upper())
        self.assertEqual(final[-1][0].upper(), second[0][0].upper())
        self.check_inputs(src, first[3], final[2], connected=connected)

    def test_stamp_connect_not(self):
        self.check_stamp(3, "NOT")

    def test_stamp_not_coincident_edge(self):
        self.check_stamp(4, "NOT COINCIDENT EDGE")

    def test_lvs_use_careful_and(self):
        src, (stmt,), (row,) = self.listing("LVS USE CAREFUL AND", 1)
        self.binary(stmt, row, "AND")
        self.check_inputs(src, row[2], row[-1])

    def test_offgrid_variables(self):
        src, statements, rows = self.listing("OFFGRID", 5)
        self.assertEqual(len(rows), 4)
        for stmt, (head, name, value) in zip(statements, rows, strict=True):
            self.assertEqual(head[0].upper(), "VARIABLE")
            self.assertIsInstance(stmt, ast.VariableDef)
            self.assertEqual(stmt.name, name[0].upper())
            self.assertFalse(stmt.environment)
            literal, = stmt.values
            self.number(literal, value)
        self.check_diagnostics(src, [], strict=True)
