"""Standalone supporting decks from the optional worked examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


ADD = "DRC RECON ADD CHECK BY LAYER"
REMOVE = "DRC RECON REMOVE CHECK BY LAYER"
BOX = "LVS BOX"
SHORTS = "LVS ISOLATE SHORTS"
ZERO = "LVS OUT OF RANGE EXCLUDE ZERO"
TRACE = "TRACE PROPERTY"
DECKS = {ADD: (1,), REMOVE: (1,), BOX: (9,), SHORTS: (4,), ZERO: (1,), TRACE: (12,)}
VALIDATE = DECKS

_WORD = re.compile(r"==|\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceSetupControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def deck(self, title):
        index, = DECKS[title]
        src = self.pages[title][index - 1]
        tree, _ = self.trees(src)
        self.check(src)
        rows = []
        for line in re.finditer(r"[^\r\n]+", src):
            end = line.start() + len(line[0].partition("//")[0])
            words = list(_WORD.finditer(src, line.start(), end))
            if words:
                rows.append(words)
        return tree.statements, rows

    def span(self, node, first, last=None):
        self.assertEqual((node.start_offset, node.end_offset), (first.start(), (last or first).end()))

    def name(self, node, word, kind=ast.TraceName):
        self.assertIsInstance(node, kind)
        self.assertTrue(node.name == (word[0].upper() if kind is ast.LayerRef else word[0]))
        self.span(node, word)

    def number(self, node, word):
        self.assertIsInstance(node, ast.NumberLiteral)
        self.assertTrue(node.value == float(word[0]))
        self.span(node, word)

    def connection(self, node, row):
        self.assertIsInstance(node, ast.Connect)
        head = row[0][0].upper()
        self.assertIn(head, ("CONNECT", "SCONNECT"))
        self.assertEqual((node.soft, node.abut_also, node.link_name), (head == "SCONNECT", False, None))
        self.assertTrue(node.layers == [w[0].upper() for w in row[1:3]])
        for i, word in enumerate(row[1:3]):
            self.name(node.layer_site(i), word, ast.LayerRef)
        if len(row) == 5:
            self.assertEqual(row[3][0].upper(), "BY")
            self.assertTrue(node.via_layer == row[4][0].upper())
            self.name(node.via_site(), row[4], ast.LayerRef)
        else:
            self.assertEqual(len(row), 3)
            self.assertIsNone(node.via_layer)

    def rule(self, node, rows, expected):
        header, comment, body, close = rows
        self.assertIsInstance(node, ast.RuleCheckBlock)
        self.assertEqual((header[1][0], close[0][0]), ("{", "}"))
        self.assertTrue(node.name == header[0][0])
        self.span(node, header[0], close[0])
        text = comment[0].string[comment[0].start():comment[-1].end()]
        self.assertTrue(text.startswith("@") and node.comments == [[text[1:].strip()]])
        op, = node.body
        self.assertIsInstance(op, ast.DRCOp)
        self.span(op, body[0], body[-1])
        n = len(expected.split())
        self.assertEqual(" ".join(w[0].upper() for w in body[:n]), expected)
        self.assertEqual(op.op, {"INTERNAL": "INT", "EXTERNAL": "EXT"}.get(expected, expected))
        layer, = op.operands
        self.name(layer, body[n], ast.LayerRef)
        limit, = op.constraints
        self.assertIsInstance(limit, ast.Constraint)
        self.assertEqual((limit.op, limit.start_offset), (body[n+1][0], body[n+1].start()))
        self.number(limit.value, body[n+2])
        options = [w[0].upper() for w in body[n+3:]]
        if options:
            self.assertEqual(options[:2], ["ABUT", "<"])
            options = ["".join(options[:3]), *options[3:]]
        self.assertTrue(op.modifiers == options)

    def recon(self, title, definitions, setup, rules):
        statements, rows = self.deck(title)
        boundary = definitions + len(setup)
        self.assertEqual(len(statements), boundary + len(rules))
        self.assertEqual(len(rows), boundary + 4 * len(rules))
        for i, (node, row) in enumerate(zip(statements[:boundary], rows[:boundary], strict=True)):
            self.span(node, row[0], row[-1])
            if i < definitions:
                self.assertIsInstance(node, ast.LayerDef)
                head, name, number = row
                self.assertEqual(head[0].upper(), "LAYER")
                self.assertTrue(node.name == name[0].upper() and node.numbers == [int(number[0])])
                continue
            expected = setup[i - definitions]
            if expected in ("CONNECT", "SCONNECT"):
                self.assertEqual(row[0][0].upper(), expected)
                self.connection(node, row)
                continue
            self.assertIsInstance(node, ast.LayerAssignment)
            self.assertTrue(node.name == row[0][0].upper())
            self.assertEqual(row[1][0], "=")
            expr = node.expression
            self.span(expr, row[2], row[-1])
            if expected == "COPY":
                self.assertIsInstance(expr, ast.UnaryOp)
                operator, operand = row[2:]
                self.name(expr.operand, operand, ast.LayerRef)
            else:
                self.assertIsInstance(expr, ast.BinaryOp)
                left, operator, right = row[2:]
                self.name(expr.left, left, ast.LayerRef)
                self.name(expr.right, right, ast.LayerRef)
            self.assertEqual((operator[0].upper(), expr.op), (expected, expected))
        for i, expected in enumerate(rules):
            start = boundary + 4 * i
            self.rule(statements[boundary + i], rows[start:start+4], expected)

    def test_add_check_layers(self):
        self.recon(ADD, 5, ("COPY", "AND", "NOT", "NOT", "ENCLOSE", "CONNECT", "AND", "SCONNECT", "CONNECT"),
                   ("INTERNAL", "EXTERNAL", "NET AREA", "EXT", "INTERNAL"))

    def test_remove_check_layers(self):
        self.recon(REMOVE, 2, ("COPY", "AND"), ("INTERNAL", "EXTERNAL"))

    def directive(self, node, row, head):
        self.assertIsInstance(node, ast.Directive)
        self.span(node, row[0], row[-1])
        keys = head.split()
        self.assertEqual([w[0].upper() for w in row[:len(keys)]], keys)
        self.assertEqual(node.keywords, keys)
        return row[len(keys):]

    def selector(self, node, word):
        self.assertIsInstance(node, ast.DeviceSelector)
        self.span(node, word)
        self.name(node.component_type, word)
        self.assertIsNone(node.component_subtype)

    def test_box_filter(self):
        (node,), (row,) = self.deck(BOX)
        device, prop, cmp, value, action = self.directive(node, row, "LVS FILTER")
        selector, field, option = node.arguments
        self.selector(selector, device)
        self.assertIsInstance(field, ast.FilterProperty)
        self.span(field, prop, value)
        self.name(field.property_name, prop)
        limit, = field.constraints
        self.assertIsInstance(limit, ast.Constraint)
        self.span(limit, cmp, value)
        self.assertEqual((limit.op, cmp[0]), ("==", "=="))
        self.number(limit.value, value)
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, action[0].upper(), option.arguments), ("SHORT", "SHORT", []))
        self.span(option, action)

    def test_short_supply_names(self):
        statements, rows = self.deck(SHORTS)
        for node, row, head in zip(statements, rows, ("LVS POWER NAME", "LVS GROUND NAME"), strict=True):
            names = self.directive(node, row, head)
            self.assertEqual(len(names), 2)
            for arg, word in zip(node.arguments, names, strict=True):
                self.name(arg, word)

    def test_absolute_property_tolerance(self):
        (node,), (row,) = self.deck(ZERO)
        self.assertIsInstance(node, ast.TraceProperty)
        self.span(node, row[0], row[-1])
        self.assertEqual([w[0].upper() for w in row[:2]], TRACE.split())
        self.assertTrue(node.device == row[2][0])
        self.selector(node.selector, row[2])
        roles = ("SOURCE", "LAYOUT", "TOLERANCE1", "ABSOLUTE")
        for field, role, word in zip(node.args, roles, row[3:], strict=True):
            self.assertIsInstance(field, ast.TraceField)
            self.assertEqual(field.kind, role)
            self.span(field, word)
            if role == "ABSOLUTE":
                self.assertEqual(word[0].upper(), role)
                self.assertIsNone(field.value)
            elif role == "TOLERANCE1":
                self.number(field.value, word)
            else:
                self.name(field.value, word)

    def test_trace_cell_list(self):
        (node,), (row,) = self.deck(TRACE)
        label, *members = self.directive(node, row, "LVS CELL LIST")
        self.assertEqual(len(members), 3)
        self.name(node.arguments[0], label)
        for arg, word in zip(node.arguments[1:], members, strict=True):
            self.name(arg, word)
