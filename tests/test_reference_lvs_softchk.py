"""Check complete external soft-check listings against independently scanned rows."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CHECK = "LVS SOFTCHK"
MAXIMUM = CHECK + " MAXIMUM RESULTS"
DECKS = {CHECK: (1, 2), MAXIMUM: (1, 2)}
VALIDATE = {MAXIMUM: (1, 2)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsSoftchkTests(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def listing(self, title, index, heads):
        src = self.pages[title][index-1]
        code = re.sub(r"//[^\r\n]*|/\*.*?\*/", lambda m: " " * len(m[0]), src, flags=re.S)
        rows = [list(re.compile(r"\S+").finditer(code, *line.span())) for line in re.finditer(r"[^\r\n]+", code)
                if line[0].strip()]
        tree, _ = self.trees(src)
        fields = []
        for node, row, head in zip(tree.statements, rows, heads, strict=True):
            words = head.split()
            self.assertEqual([m[0].upper() for m in row[:len(words)]], words)
            self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
            self.assertTrue(node.source_text == src[row[0].start():row[-1].end()])
            if head != "SCONNECT":
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, words)
                self.assertIsNone(node.property_block)
            fields.append(row[len(words):])
        return src, tree.statements, fields

    def field(self, node, word, kind):
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), word.span())
        self.assertTrue(node.source_text == word[0])
        if kind is ast.GeometryOption:
            self.assertEqual((node.kind, node.arguments), (word[0].upper(), []))
        elif kind is ast.LayerRef:
            self.assertTrue(node.name == word[0].upper())
        else:
            self.assertTrue(node.value == int(word[0]))

    def test_checks_with_connection(self):
        src, (connection, *checks), (inputs, *rows) = self.listing(CHECK, 1, ("SCONNECT", CHECK, CHECK))
        upper, lower = inputs
        self.assertIsInstance(connection, ast.Connect)
        self.assertTrue(connection.soft and connection.layers == [upper[0], lower[0]])
        self.assertEqual((connection.via_layer, connection.link_name, connection.abut_also), (None, None, False))
        for i, word in enumerate(inputs):
            self.field(connection.layer_site(i), word, ast.LayerRef)
        expected = [("semantic.connect.unknown_layer", "error", *w.span()) for w in inputs]
        expected.append(("semantic.connect.upper_unconnected", "error", *upper.span()))
        for node, (target, side), selector in zip(checks, rows, ("UPPER", "LOWER"), strict=True):
            self.assertTrue(target[0] == lower[0])
            self.assertEqual(side[0].upper(), selector)
            layer, option = node.arguments
            self.field(layer, target, ast.LayerRef)
            self.field(option, side, ast.GeometryOption)
            expected.append(("semantic.reference.undefined", "error", *target.span()))
        self.check_diagnostics(src, expected)
        self.check(f"LAYER {upper[0]} 41\nLAYER {lower[0]} 42\nCONNECT {upper[0]}\n" + src)

    def test_standalone_check(self):
        src, (node,), ((layer, side, flag),) = self.listing(CHECK, 2, (CHECK,))
        self.assertEqual((side[0].upper(), flag[0].upper()), ("UPPER", "ALL"))
        target, selector, all_nodes = node.arguments
        self.field(target, layer, ast.LayerRef)
        self.field(selector, side, ast.GeometryOption)
        self.field(all_nodes, flag, ast.GeometryOption)
        self.check_diagnostics(src, [
            ("semantic.reference.undefined", "error", *layer.span()),
            ("semantic.lvs_softchk.not_lower", "error", *layer.span()),
        ])
        self.check(f"LAYER {layer[0]} 42\nCONNECT 41\nSCONNECT 41 42\n" + src)

    def test_limits(self):
        for i, kind in zip(VALIDATE[MAXIMUM], (ast.GeometryOption, ast.NumberLiteral), strict=True):
            with self.subTest(block=i):
                src, (node,), ((word,),) = self.listing(MAXIMUM, i, (MAXIMUM,))
                value, = node.arguments
                self.field(value, word, kind)
                if kind is ast.GeometryOption:
                    self.assertEqual(word[0].upper(), "ALL")
                self.check_diagnostics(src, [])
