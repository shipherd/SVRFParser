"""Check each complete external listing independently of SVRF tokenization."""

import ast as python_ast
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX REDUCE PARALLEL MOS"
DECKS = {TITLE: (1, 2, 3, 4, 5, 6, 7, 8, 9)}
VALIDATE = {TITLE: (1, 3, 5, 6, 7, 8, 9)}
_WORD = re.compile(r"\w+")
_OPS = {python_ast.Add: "+", python_ast.Sub: "-", python_ast.Mult: "*", python_ast.Div: "/",
        python_ast.USub: "-", python_ast.UAdd: "+"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceParallelMosTests(CrossParserChecks):
    def span(self, node, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, self.src[start:end])
        for pos, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (self.src.count("\n", 0, pos)+1, pos - self.src.rfind("\n", 0, pos)))

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(set(pages), {TITLE})
        self.assertEqual(tuple(range(1, len(pages[TITLE])+1)), DECKS[TITLE])
        for index, src in enumerate(pages[TITLE], 1):
            with self.subTest(index=index):
                self.src = src
                tree, _ = self.trees(src)
                node, = tree.statements
                self.span(node, len(src)-len(src.lstrip()), len(src.rstrip()))
                if index in VALIDATE[TITLE]:
                    self.directive(node)
                    self.check(src)
                else:
                    self.device(node)

    def device(self, node):
        self.assertIsInstance(node, ast.Device)
        words = list(_WORD.finditer(self.src))
        values = [m[0].upper() for m in words]
        self.assertEqual(values[0], "DEVICE")
        self.assertEqual([node.device_type, node.device_name, node.seed_layer], values[1:4])
        self.assertEqual(node.pins, list(zip(values[4:12:2], values[5:12:2])))
        self.assertEqual(node.aux_layers, values[12:15])
        self.assertEqual(node.netlist_options, [(values[16], words[17][0])] if len(words) > 15 else [])
        # Auxiliary layer sites include their delimiters; pin sites exclude pin labels.
        aux = list(re.finditer(r"\S+", self.src))[7:10]
        expected = []
        for field, role, matches in (("seed_layer", "seed", words[3:4]), ("pins", "pin", words[4:12:2]),
                                      ("aux_layers", "aux", aux)):
            for i, token in enumerate(matches):
                self.span(node.layer_site(field, i), *token.span())
                expected.append(("semantic.device.unknown_" + role + "_layer", "error", *token.span()))
        self.check_diagnostics(self.src, expected)

    def directive(self, node):
        self.assertIsInstance(node, ast.Directive)
        src = self.src
        opening = src.find("[")
        words = list(re.finditer(r"\S+", src if opening < 0 else src[:opening]))
        self.assertEqual(node.keywords, TITLE.split())
        self.assertEqual(node.keywords, [m[0].upper() for m in words[:4]])
        args = iter(node.arguments)
        i = 4
        while words[i][0].upper() not in {"NO", "YES"}:
            name = next(args)
            self.assertIsInstance(name, ast.TraceName)
            self.assertEqual(name.name, words[i][0])
            self.span(name, *words[i].span())
            i += 1
        while i < len(words):
            token = words[i]
            option = next(args)
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, token[0].upper())
            self.assertIn(option.kind, {"NO", "YES", "SAMEWL", "R"})
            if option.kind == "R":
                i += 1
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(words[i][0]))
                self.span(value, *words[i].span())
            else:
                self.assertFalse(option.arguments)
            self.span(option, token.start(), words[i].end())
            i += 1
        if opening < 0:
            self.assertIsNone(node.property_block)
        else:
            end = src.rindex("]")+1
            self.assertEqual(next(args), src[opening:end])
            self.program(node.property_block, opening, end)
        self.assertEqual(list(args), [])

    def program(self, block, opening, end):
        self.assertIsInstance(block, ast.PropertyBlock)
        self.span(block, opening, end)
        rows = list(re.compile(r"[^\s\]](?:[^\r\n\]]*[^\s\]])?").finditer(self.src, opening+1, end-1))
        header, *body = rows
        keyword, *names = _WORD.finditer(self.src, *header.span())
        self.assertEqual(keyword[0].upper(), "EFFECTIVE")
        self.assertEqual(block.properties, [m[0].upper() for m in names])
        control, = block.controls
        self.assertEqual(control.kind, keyword[0].upper())
        self.span(control, *header.span())
        for name, token in zip(control.arguments, names, strict=True):
            self.assertIsInstance(name, ast.TraceName)
            self.assertEqual(name.name, token[0])
            self.span(name, *token.span())
        # These arithmetic assignments are also valid Python. Use its independent
        # operator tree and source columns as an oracle for every subexpression.
        for statement, line in zip(block.body, body, strict=True):
            expected, = python_ast.parse(line[0]).body
            self.assertIsInstance(statement, ast.LayerAssignment)
            self.assertEqual(statement.name, expected.targets[0].id.upper())
            self.span(statement, *line.span())
            self.expression(statement.expression, expected.value, line.start())

    def expression(self, node, expected, start):
        self.span(node, start + expected.col_offset, start + expected.end_col_offset)
        if isinstance(expected, python_ast.BinOp):
            self.assertIsInstance(node, ast.BinaryOp)
            self.assertEqual(node.op, _OPS[type(expected.op)])
            self.expression(node.left, expected.left, start)
            self.expression(node.right, expected.right, start)
        elif isinstance(expected, python_ast.UnaryOp):
            self.assertIsInstance(node, ast.UnaryOp)
            self.assertEqual(node.op, _OPS[type(expected.op)])
            self.expression(node.operand, expected.operand, start)
        elif isinstance(expected, python_ast.Call):
            self.assertIsInstance(node, ast.FuncCall)
            self.assertEqual(node.name, expected.func.id.upper())
            for arg, child in zip(node.args, expected.args, strict=True):
                self.expression(arg, child, start)
        elif isinstance(expected, python_ast.Name):
            self.assertIsInstance(node, ast.LayerRef)
            self.assertEqual(node.name, expected.id.upper())
        else:
            self.assertIsInstance(expected, python_ast.Constant)
            self.assertIsInstance(node, ast.NumberLiteral)
            self.assertEqual(node.value, expected.value)
