"""Whole worked examples combining closed keyword choices with other SVRF."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.command_dictionary import COMMANDS
from svrf_parser.modifiers import QuotedScalar
from svrf_parser.svrf_spec.dictionary_source import build_dictionary
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import WorkedInventory, reference_pages


_VALIDATE = {
    "LVS ABORT ON ERC ERROR": (1,),
    "LVS CENTER DEVICE LOCATION": (1,),
    "LVS CLONE BY LVS BOX CELLS": (2,),
    "LVS EXPAND ON ERROR": (1,),
    "LVS NETLIST BOX CONTENTS": (1,),
    "LVS NETLIST FILTER DEVICES": (4,),
    "LVS NETLIST UNNAMED BOX PINS": (1,),
    "LVS PRECISE INTERACTION": (1,),
    "LVS PRESERVE BOX CELLS": (1,),
    "PERC LDL ENABLE 3DAWARE": (1,),
    "PERC VOLTAGE TRACE DISTANCE ENABLE": (1,),
    "PERC WARNING OPTION": (1,),
    "PEX CONTACT CAPACITANCE": (3,),
    "PEX LEF EXTRACT CELL OBSTRUCTIONS": (2,),
    "PEX LEFDEF IGNORE BACKSLASH": (3,),
    "PEX NETLIST LPE USING EXTMODE": (1, 3, 4),
    "PEX NETLIST VIRTUAL CONNECT": (1,),
}
_DECKS = {
    **_VALIDATE,
    "LAYOUT DEPTH": (2,),
    "LVS ABORT ON BAD DFM ACCESS": (1,),
    "LVS ABORT ON DEVICE CELL CONFLICT": (1,),
    "LVS ABORT ON SOFTCHK": (1,),
    "LVS NETLIST BUILTIN PROPERTY CONVERSION": (1,),
    "LVS NETLIST FILTER DEVICES": (1, 2, 4),
    "LVS SPICE CULL PRIMITIVE SUBCIRCUITS": (1,),
    "PERC LDL ENABLE CELL BASED FLOW": (1, 2),
}

# These choices are part of Directive.keywords in the legacy AST.
_KEYWORD_CHOICES = {"LAYOUT DEPTH", "LVS ABORT ON SOFTCHK", "LVS NETLIST FILTER DEVICES",
                     "PEX CONTACT CAPACITANCE"}

_FIELD_TYPES = {
    "PEX REPORT SHORTS": (ast.TraceName,),
    "LAYOUT BASE LAYER": (ast.LayerRef,) * 3,
    "PERC LDL PROBE PAD LAYERS": (ast.LayerRef,) * 2,
    "PEX VIA CAPACITANCE": (ast.GeometryOption,) * 2,
    "DFM YS AUTOSTART": (ast.TraceName, ast.TraceName),
    "ERC SELECT CHECK": (ast.StringLiteral, ast.StringLiteral),
    "HCELL": (ast.TraceName, ast.TraceName),
    "LAYOUT PRESERVE": (ast.GeometryOption,) * 3,
    "LVS AUTO EXPAND": (ast.GeometryOption,) * 2,
    "LVS BOX": (ast.TraceName, ast.TraceName),
    "LVS FILTER": (ast.DeviceSelector, ast.GeometryOption),
    "LVS FILTER UNUSED OPTION": (ast.GeometryOption, ast.GeometryOption),
    "LVS GROUND NAME": (ast.StringLiteral,),
    "LVS HCELL REPORT": (ast.TraceName,),
    "LVS POWER NAME": (ast.StringLiteral,),
    "LVS PRESERVE BOX PORTS": (ast.GeometryOption,),
    "LVS PUSH DEVICES": (ast.GeometryOption,),
    "LVS REPORT": (QuotedScalar,),
    "LVS SELECT DEVICE BY SEED LAYER": (ast.LayerRef,),
    "MASK SVDB DIRECTORY": (ast.StringLiteral, ast.GeometryOption, ast.GeometryOption),
    "PERC REPORT": (QuotedScalar,),
    "PERC LDL LAYOUT REDUCE TOP LAYERS": (ast.LayerRef,) * 6,
    "PERC REPORT OPTION": (ast.GeometryOption,),
    "PEX BA MAPFILE": (ast.TraceName, ast.GeometryOption),
    "PEX NETLIST": (ast.StringLiteral, ast.GeometryOption, ast.GeometryOption),
    "PEX NETLIST UNSHORT DEVICE PINS": (ast.NumberLiteral,),
    "PORT LAYER TEXT": (ast.LayerRef, ast.LayerRef, ast.StringLiteral),
}

# One statement per line here, except for bracketed device programs and
# opaque TVF bodies. Keep matches in the original block for source offsets.
_FIELD = re.compile(r'//[^\r\n]*|"(?:\\.|[^"\\])*"|\[\s*/\*.*?\*/\s*\]|\[[^]]*\]|[^\s\[]+', re.S)


def _rows(source):
    row = []
    for field in _FIELD.finditer(source):
        if field[0].startswith("//"):
            continue
        if row and "\n" in source[row[-1].end():field.start()]:
            yield row
            row = []
        row.append(field)
    if row:
        yield row


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "Requires the local SVRF reference")
class ReferenceClosedContexts(CrossParserChecks):
    def site(self, node, first, last=None):
        self.assertEqual((node.start_offset, node.end_offset), (first.start(), (last or first).end()))

    def field(self, kind, value, word):
        self.assertIs(type(value), kind)
        if isinstance(value, ast.AstNode):
            self.site(value, word)
        if kind is ast.GeometryOption:
            self.assertEqual((value.kind, value.arguments), (word[0].upper(), []))
        elif kind is ast.DeviceSelector:
            self.field(ast.TraceName, value.component_type, word)
        elif kind is ast.TraceName:
            self.assertTrue(value.name == word[0])
        elif kind is ast.LayerRef:
            self.assertTrue(value.name == word[0].upper())
        elif kind is ast.StringLiteral:
            self.assertTrue(value.value == word[0].strip('"'))
        elif kind is QuotedScalar:
            self.assertTrue(value == word[0].strip('"'))
        elif kind is ast.NumberLiteral:
            self.assertEqual(value.value, float(word[0]))
        else:
            self.assertTrue(value == word[0].upper())

    def directive(self, node, row, words):
        self.assertIsInstance(node, ast.Directive)
        self.assertIsNone(node.property_block)
        if head := self.inventory.closed.get(tuple(words)):
            self.assertEqual(COMMANDS[head].route, "closed")
            size = len(words) if head in _KEYWORD_CHOICES else len(head.split())
            self.assertEqual(node.keywords, words[:size])
            self.assertTrue(all(type(word) is str for word in node.keywords + node.arguments))
            self.assertEqual(node.arguments, words[size:])
            return head

        if words[:2] == ["TVF", "FUNCTION"]:
            self.assertEqual(node.keywords, words[:2])
            self.assertTrue(node.arguments == [row[2][0], row[3][0]])
            return
        prefix = max((h for h in self.inventory.heads if tuple(words[:len(h)]) == h), key=len)
        head = " ".join(prefix)
        size = len(prefix)
        self.assertEqual(node.keywords, words[:size])
        fields, args = row[size:], node.arguments
        if head == "ERC SELECT CHECK":
            option, *args = args
            self.assertIsInstance(option, ast.GeometryOption)
            self.site(option, fields[0], fields[1])
            self.assertEqual((option.kind, option.arguments), (" ".join(words[size:size + 2]), []))
            fields = fields[2:]
        types = _FIELD_TYPES.get(head, (str,) * len(fields))
        for kind, arg, word in zip(types[:len(fields)], args, fields, strict=True):
            self.field(kind, arg, word)
        if head in {"LVS REPORT", "PERC REPORT", "LAYOUT SYSTEM"}:
            self.site(node.argument_site(0), fields[0])

    def device(self, node, row):
        self.assertIsInstance(node, ast.Device)
        self.assertIsNone(node.device_type)
        self.assertTrue((node.device_name, node.seed_layer) == (row[1][0].upper(), row[2][0].upper()))
        pins = row[3:]
        if pins[-1][0].startswith("["):
            block = pins.pop()
            spec = node.property_specification
            self.site(spec, block)
            if re.fullmatch(r"\[\s*\d+(?:\.\d+)?\s*\]", block[0]):
                self.assertIsInstance(spec, ast.DeviceParameters)
                number, = spec.values
                self.assertIsInstance(number, ast.NumberLiteral)
                self.assertEqual(number.value, float(block[0][1:-1]))
            else:
                self.assertIsInstance(spec, ast.PropertyBlock)
                declaration = re.search(r"(?im)^\s*PROPERTY\s+([^\r\n]+)", block[0])
                self.assertIsNotNone(declaration)
                self.assertTrue(spec.properties == [v.strip().upper() for v in declaration[1].split(",")])
                assignments = re.finditer(r"(?m)^[ \t]*(\w+)[ \t]*=[^\r\n]*\S", block[0])
                for assignment, match in zip(spec.body, assignments, strict=True):
                    self.assertIsInstance(assignment, ast.LayerAssignment)
                    self.assertTrue(assignment.name == match[1].upper())
                    self.assertEqual((assignment.start_offset, assignment.end_offset),
                                     (block.start() + match.start(1), block.start() + match.end()))
        else:
            self.assertIsNone(node.property_specification)
        expected = [re.fullmatch(r"(\w+)(?:\((\w+)\))?", pin[0].upper()).groups() for pin in pins]
        self.assertTrue(node.pins == expected)

    def load(self, node, row):
        self.assertIsInstance(node, ast.PercLoad)
        self.assertTrue(node.function == row[2][0].upper())
        init, select, *procedures = node.body
        for control, word in ((init, row[3]), (select, row[5])):
            self.assertIsInstance(control, ast.Directive)
            self.assertEqual(control.keywords, [word[0].upper()])
        self.site(init, row[3], row[4])
        self.site(select, row[5])
        argument, = init.arguments
        self.field(ast.StringLiteral, argument, row[4])
        self.assertEqual(select.arguments, [])
        for proc, word in zip(procedures, row[6:], strict=True):
            self.field(ast.StringLiteral, proc, word)

    def statement(self, node, row):
        self.site(node, row[0], row[-1])
        words = [field[0].upper() for field in row]
        if words[0] == "DEVICE":
            self.device(node, row)
        elif words[:2] == ["PERC", "LOAD"]:
            self.load(node, row)
        elif words[0] == "SCONNECT":
            self.assertIsInstance(node, ast.Connect)
            self.assertTrue(node.soft and node.layers == words[1:3])
            self.assertEqual(words[3], "BY")
            self.assertTrue(node.via_layer == words[4])
            for i in range(2):
                self.site(node.layer_site(i), row[i + 1])
            self.site(node.via_site(), row[4])
        elif words[1:3] == ["=", "NET"]:
            self.assertIsInstance(node, ast.LayerAssignment)
            self.assertTrue(node.name == words[0])
            op = node.expression
            self.assertIsInstance(op, ast.DRCOp)
            self.assertEqual(op.op, words[2])
            self.site(op, row[2], row[4])
            layer, name = op.operands
            self.field(ast.LayerRef, layer, row[3])
            self.field(ast.StringLiteral, name, row[4])
        else:
            return self.directive(node, row, words)

    def guarded(self, nodes, rows):
        undef, guard = nodes
        reset, condition, body, end = rows
        self.assertIsInstance(undef, ast.Directive)
        self.assertEqual(undef.keywords, ["#UNDEFINE"])
        self.assertTrue(undef.arguments == [reset[1][0].upper()])
        self.site(undef, reset[0], reset[1])
        self.assertIsInstance(guard, ast.IfDef)
        self.assertEqual((condition[0][0].upper(), end[0][0].upper()), ("#IFDEF", "#ENDIF"))
        self.assertTrue(guard.name == condition[1][0].upper() == reset[1][0].upper())
        self.assertFalse(guard.negated)
        self.assertIsNone(guard.value)
        self.assertEqual(guard.else_body, [])
        self.site(guard, condition[0], end[0])
        child, = guard.then_body
        return self.statement(child, body)

    def test_whole_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        self.inventory = WorkedInventory(build_dictionary(root))
        pages = dict(reference_pages(root, titles=_DECKS))
        for title, indices in _DECKS.items():
            for index in indices:
                with self.subTest(topic=title, block=index):
                    source = pages[title][index - 1]
                    rows = list(_rows(source))
                    self.assertGreater(len(rows), 1)
                    tree, _ = self.trees(source)
                    if title == "PERC VOLTAGE TRACE DISTANCE ENABLE":
                        self.assertEqual(self.guarded(tree.statements, rows), title)
                    else:
                        heads = [self.statement(n, r) for n, r in zip(tree.statements, rows, strict=True)]
                        expected = [title]
                        if title == "LVS ABORT ON ERC ERROR":
                            expected.insert(0, "LVS EXECUTE ERC")
                        self.assertEqual([head for head in heads if head], expected)
                    if index in _VALIDATE.get(title, ()):
                        self.check(source)
