"""Check SVRF listings independently of the adjacent SPICE netlists."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import chapter_blocks, reference_pages


_NETS = "LVS PREFER NETS"
_PORT = "LVS PREFER PORT NETS"
_FIELD = re.compile(r'"[^"\r\n]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsPrefer(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={_NETS, _PORT}))

    def located(self, node, kind, first, last=None):
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset),
                         (first.start(), (last or first).end()))

    def listing(self, src, count):
        # These listings have one statement per nonblank line. Derive all
        # expected positions from the input, never from parser token ranges.
        rows = [list(_FIELD.finditer(src, *line.span()))
                for line in re.finditer(r"[^\r\n]+", src) if line[0].strip()]
        self.assertEqual(len(rows), count)
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual(len(tree.statements), count)
        return list(zip(tree.statements, rows, strict=True))

    def check_port(self, node, row):
        self.assertEqual(len(row), 5)
        self.located(node, ast.Directive, row[0], row[-1])
        self.assertEqual(node.keywords, _PORT.split())
        self.assertEqual(node.arguments, ["YES"])
        self.assertEqual(row[-1][0].upper(), "YES")

    def check_nets(self, node, row, types, side=None):
        self.assertEqual(len(row), 4 + len(types) + int(bool(side)))
        self.located(node, ast.Directive, row[0], row[-1])
        self.assertEqual(node.keywords, _NETS.split())
        group, *tail = node.arguments
        self.located(group, ast.GeometryOption, row[3], row[3 + len(types)])
        self.assertEqual(group.kind, "FILTER")
        for field, kind, token in zip(group.arguments, types, row[4:4 + len(types)], strict=True):
            self.located(field, kind, token)
            if kind is ast.TraceName:
                self.assertEqual(field.name, token[0])
            else:
                self.assertEqual(field.value, token[0][1:-1])
        self.assertEqual(len(tail), int(bool(side)))
        if side:
            self.located(tail[0], ast.GeometryOption, row[-1])
            self.assertEqual((tail[0].kind, tail[0].arguments), (side, []))

    def test_port_nets_full_svrf_example(self):
        # Examples 2 and 3 are the before/after SPICE circuits.
        self.assertEqual(len(self.pages[_PORT]), 3)
        (command, row), port = self.listing(self.pages[_PORT][0], 2)
        self.check_port(*port)
        self.located(command, ast.Directive, row[0], row[-1])
        self.assertEqual(command.keywords, ["LVS", "FILTER"])
        device, prop, action = command.arguments
        self.located(device, ast.DeviceSelector, row[2])
        self.located(device.component_type, ast.TraceName, row[2])
        self.assertEqual(device.component_type.name, row[2][0])
        self.located(prop, ast.FilterProperty, row[3])
        self.located(prop.property_name, ast.TraceName, row[3])
        self.assertEqual(prop.property_name.name, row[3][0])
        self.located(action, ast.GeometryOption, row[4])
        self.assertEqual((action.kind, action.arguments), ("SHORT", []))

    def test_description_patterns(self):
        src = chapter_blocks(self.root, "LVS Prefer Nets")[0]
        nets, = self.listing(src, 1)
        self.check_nets(*nets, [ast.StringLiteral, ast.StringLiteral])
        first, second = nets[0].arguments[0].arguments
        self.assertIn("?", first.value)
        self.assertNotIn("?", second.value)

    def test_description_precedence(self):
        src = chapter_blocks(self.root, "LVS Prefer Port Nets")[0]
        nets, port = self.listing(src, 2)
        self.check_nets(*nets, [ast.StringLiteral])
        self.check_port(*port)

    def test_nets_adapted_omissions(self):
        # Two variable lists and the intervening deck have omission markers.
        # Remove only those markers. This is not a complete example block.
        original, = self.pages[_NETS]
        src, omissions = re.subn(r"\.[ \t]+\.[ \t]+\.", "", original)
        self.assertEqual(omissions, 3)
        rows = self.listing(src, 7)
        self.check_nets(*rows[4], [ast.TraceName, ast.TraceName])
        self.check_nets(*rows[5], [ast.StringLiteral, ast.StringLiteral], "SOURCE")
        self.check_nets(*rows[6], [ast.StringLiteral, ast.StringLiteral], "LAYOUT")
        names = rows[4][0].arguments[0].arguments
        for (variable, row), (supply, fields), kind, ref in zip(
                rows[:2], rows[2:4], ("POWER", "GROUND"), names, strict=True):
            self.located(variable, ast.VariableDef, row[0], row[-1])
            self.assertEqual(variable.name, ref.name.upper())
            self.located(supply, ast.Directive, fields[0], fields[-1])
            self.assertEqual(supply.keywords, ["LVS", kind, "NAME"])
            net, = supply.arguments
            self.located(net, ast.TraceName, fields[-1])
            self.assertEqual(net.name, ref.name)
            self.assertEqual(fields[-1][0], ref.name)
            for value, word in zip(variable.values, row[2:], strict=True):
                self.located(value, ast.StringLiteral, word)
                self.assertEqual(value.value, word[0][1:-1])
