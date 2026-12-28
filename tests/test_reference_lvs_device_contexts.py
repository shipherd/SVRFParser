"""Check complete device listings from an optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


PROMOTIONS = "LVS SHOW SEED PROMOTIONS"
COMMENTS = "LVS NETLIST COMMENT CODED PROPERTIES"


def source_rows(src):
    # Match against the original string so comments and indentation still count.
    token = re.compile(r"\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\w+|\S")
    return [list(token.finditer(src, *line.span()))
            for line in re.finditer(r"(?m)^.*?(?=//|$)", src) if line[0].strip()]


def name(token):
    return token[0].upper()


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsDeviceContexts(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={PROMOTIONS, COMMENTS}))

    def assert_node(self, node, kind, first, last=None):
        self.assertIsInstance(node, kind)
        start, end = first.start(), (last or first).end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, first.string[start:end])

    def assert_layer(self, node, token):
        self.assert_node(node, ast.LayerRef, token)
        self.assertEqual(node.name, name(token))

    def assert_device(self, device, header, last, pins):
        self.assert_node(device, ast.Device, header[0], last)
        self.assertIsNone(device.device_type)
        self.assertEqual((device.device_name, device.seed_layer), (name(header[1]), name(header[2])))
        self.assert_layer(device.layer_site("seed_layer"), header[2])
        self.assertEqual(device.pins, [(name(layer), name(role) if role else None) for layer, role in pins])
        for i, (layer, _) in enumerate(pins):
            self.assert_layer(device.layer_site("pins", i), layer)
        self.assertEqual(device.aux_layers, [])

    def assert_assignment(self, stmt, row, kind):
        self.assert_node(stmt, ast.LayerAssignment, row[0], row[-1])
        self.assertEqual(stmt.name, name(row[0]))
        self.assert_node(stmt.expression, kind, row[2], row[-1])
        return stmt.expression

    def check_context(self, src, missing):
        self.check_diagnostics(src, [(code, "error", *token.span())
                                     for code, tokens in missing.items() for token in tokens])
        layers = dict.fromkeys(name(token) for tokens in missing.values() for token in tokens)
        prefix = "".join(f"LAYER {layer} {i}\n" for i, layer in enumerate(layers, 1))
        self.check(prefix + src)

    def test_show_seed_promotions(self):
        src = self.pages[PROMOTIONS][0]
        first, second, connection, header = source_rows(src)
        tree, _ = self.trees(src)
        self.assert_node(tree, ast.Program, first[0], header[-1])
        one, two, connect, device = tree.statements
        for stmt, row, op in ((one, first, "NOT"), (two, second, "AND")):
            expr = self.assert_assignment(stmt, row, ast.BinaryOp)
            self.assertEqual(expr.op, op)
            self.assert_layer(expr.left, row[2])
            self.assert_layer(expr.right, row[4])

        _, a, b, c, _, via = connection
        self.assert_node(connect, ast.Connect, connection[0], via)
        self.assertFalse(connect.soft)
        self.assertFalse(connect.abut_also)
        self.assertIsNone(connect.link_name)
        self.assertEqual(connect.layers, [name(a), name(b), name(c)])
        for i, token in enumerate((a, b, c)):
            self.assert_layer(connect.layer_site(i), token)
        self.assertEqual(connect.via_layer, name(via))
        self.assert_layer(connect.via_site(), via)

        self.assertEqual(len(header[3:]), 4)
        self.assert_device(device, header, header[-1], [(pin, None) for pin in header[3:]])
        self.assertIsNone(device.property_specification)
        self.assertEqual(device.seed_layer, two.name)
        self.assertEqual(connect.layers[2], one.name)
        self.assertEqual([layer for layer, _ in device.pins[1:3]], [one.name, one.name])
        self.check_context(src, {
            "semantic.reference.undefined": [first[2], first[4], second[2], second[4]],
            "semantic.connect.unknown_layer": [a, b],
            "semantic.connect.unknown_via": [via],
            "semantic.device.unknown_pin_layer": [header[3], header[6]],
        })

    def assert_call(self, call, tokens):
        self.assert_node(call, ast.FuncCall, tokens[0], tokens[-1])
        self.assertEqual(call.name, name(tokens[0]))
        if len(tokens) == 3:
            self.assertEqual(call.args, [])
        else:
            arg, = call.args
            self.assert_layer(arg, tokens[2])

    def test_netlist_comment_coded_properties(self):
        src = self.pages[COMMENTS][0]
        header, (opening,), outputs, *rows, (closing,) = source_rows(src)
        tree, _ = self.trees(src)
        self.assert_node(tree, ast.Program, header[0], closing)
        device, = tree.statements
        self.assert_device(device, header, closing, [(header[3], header[5]), (header[7], header[9])])
        block = device.property_specification
        self.assert_node(block, ast.PropertyBlock, opening, closing)
        self.assertEqual(block.properties, [name(t) for t in outputs[1::2]])
        self.assertEqual(block.controls, [])
        kinds = (ast.NumberLiteral, ast.NumberLiteral, ast.BinaryOp, ast.BinaryOp,
                 ast.FuncCall, ast.FuncCall, ast.BinaryOp)
        exprs = [self.assert_assignment(stmt, row, kind)
                 for stmt, row, kind in zip(block.body, rows, kinds, strict=True)]
        for expr, row in zip(exprs[:2], rows[:2]):
            self.assertEqual(expr.value, float(row[2][0]))

        for i in (2, 3):
            product, row = exprs[i], rows[i]
            self.assertEqual(product.op, "*")
            self.assert_layer(product.left, row[2])
            ratio = product.right
            self.assert_node(ratio, ast.BinaryOp, row[4], row[-1])
            self.assertEqual(ratio.op, "/")
            self.assert_call(ratio.left, row[5:8])
            denominator = row[9:-1]
            if i == 2:
                self.assert_node(ratio.right, ast.BinaryOp, denominator[0], denominator[-1])
                self.assertEqual(ratio.right.op, "*")
                self.assert_call(ratio.right.left, denominator[1:4])
                self.assert_call(ratio.right.right, denominator[5:8])
            else:
                self.assert_call(ratio.right, denominator)

        for i in (4, 5):
            self.assert_call(exprs[i], rows[i][2:])
            self.assertEqual(exprs[i].args[0].name, device.seed_layer)
        total = exprs[6]
        self.assertEqual(total.op, "+")
        for term, tokens in ((total.left, rows[6][2:5]), (total.right, rows[6][6:])):
            self.assert_node(term, ast.BinaryOp, tokens[0], tokens[-1])
            self.assertEqual(term.op, "*")
            self.assert_layer(term.left, tokens[0])
            self.assert_layer(term.right, tokens[2])
        self.assertEqual(block.properties, [block.body[i].name for i in (6, 4, 5)])
        self.check_context(src, {
            "semantic.device.unknown_seed_layer": [header[2]],
            "semantic.device.unknown_pin_layer": [header[3], header[7]],
            "semantic.reference.undefined": [rows[4][4], rows[5][4]],
        })
