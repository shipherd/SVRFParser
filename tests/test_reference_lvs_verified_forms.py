"""Check complete LVS listings against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_PEEK = "LVS BOX PEEK LAYER"
_GLOBAL = "LVS GLOBAL LAYOUT NAME"
_GATES = "LVS RECOGNIZE GATES"
_SWITCHES = ("LVS NL PIN LOCATIONS", "LVS SPICE ALLOW INLINE PARAMETERS")
_SOFTCHK = "LVS SOFTCHK"

VALIDATE = {title: (1,) for title in (_PEEK, _GLOBAL, _GATES, *_SWITCHES)}
DECKS = {**VALIDATE, _SOFTCHK: (1,)}

_COMMENT = re.compile(r"//[^\r\n]*|/\*.*?\*/", re.S)
_FIELD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsVerifiedForms(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def listing(self, title, heads):
        index = DECKS[title][0]
        src = self.pages[title][index - 1]
        # These listings have one statement per line, with no quoted fields.
        code = _COMMENT.sub(lambda m: " " * len(m[0]), src)
        rows = [list(_FIELD.finditer(code, *line.span())) for line in re.finditer(r"[^\r\n]+", code)
                if line[0].strip()]
        tree, _ = self.trees(src)
        fields = []
        for node, row, head in zip(tree.statements, rows, heads, strict=True):
            keys = head.split()
            self.assertTrue([w[0].upper() for w in row[:len(keys)]] == keys)
            self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
            if head not in {"LAYER", "SCONNECT"}:
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, keys)
                self.assertIsNone(node.property_block)
            fields.append(row[len(keys):])
        if title in VALIDATE:
            self.check(src)
        return src, tree.statements, fields

    def field(self, node, kind, word):
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), word.span())
        if kind is ast.GeometryOption:
            self.assertEqual((node.kind, node.arguments), (word[0].upper(), []))
        elif kind is ast.StringLiteral:
            self.assertTrue(node.value == word[0])
        else:
            self.assertTrue(node.name == (word[0].upper() if kind is ast.LayerRef else word[0]))

    def scalars(self, node, words, count):
        self.assertEqual(len(words), count)
        self.assertTrue(all(type(arg) is str for arg in node.arguments))
        self.assertTrue(node.arguments == [w[0] for w in words])

    def test_box_peek_layer(self):
        heads = ("LAYER", "LVS BOX", _PEEK, "MASK SVDB DIRECTORY")
        src, (decl, box, peek, mask), rows = self.listing(_PEEK, heads)
        (name, number), (mode, cell), (layer,), output = rows
        self.assertIsInstance(decl, ast.LayerDef)
        self.assertTrue(decl.name == name[0].upper() and decl.numbers == [int(number[0])])
        option, target = box.arguments
        self.field(option, ast.GeometryOption, mode)
        self.field(target, ast.TraceName, cell)
        ref, = peek.arguments
        self.field(ref, ast.LayerRef, layer)
        self.assertTrue(ref.name == decl.name)
        kinds = (ast.StringLiteral, ast.GeometryOption, ast.GeometryOption)
        for arg, kind, word in zip(mask.arguments, kinds, output, strict=True):
            self.field(arg, kind, word)

        undeclared = " " * decl.end_offset + src[decl.end_offset:]
        self.check_diagnostics(undeclared, [("semantic.reference.undefined", "error", *layer.span())])

    def test_global_names(self):
        src, nodes, rows = self.listing(_GLOBAL, (_GLOBAL, _GLOBAL))
        for node, words, count in zip(nodes, rows, (4, 2), strict=True):
            self.scalars(node, words, count)
        truncated = src[:rows[-1][0].end()]
        self.check_diagnostics(truncated, [
            ("semantic.directive.missing_argument", "error", nodes[-1].start_offset, len(truncated))
        ])

    def test_closed_switches(self):
        for title in _SWITCHES:
            with self.subTest(topic=title, block=1):
                src, (node,), (words,) = self.listing(title, (title,))
                self.scalars(node, words, 1)
                self.assertEqual(node.arguments, ["NO"])
                invalid = src[:words[0].start()] + "BADMODE"
                self.check_diagnostics(invalid, [
                    ("semantic.directive.invalid_value", "error", node.start_offset, len(invalid))
                ])

    def test_gate_recognition(self):
        heads = ("LVS POWER NAME", "LVS GROUND NAME", _GATES)
        src, (power, ground, gates), rows = self.listing(_GATES, heads)
        for node, row in zip((power, ground), rows[:2], strict=True):
            supply, = node.arguments
            word, = row
            self.field(supply, ast.TraceName, word)
        self.assertNotEqual(power.arguments[0].name, ground.arguments[0].name)
        mode, = gates.arguments
        self.assertIsInstance(mode, ast.GeometryOption)
        self.assertEqual((mode.kind, mode.arguments), ("ALL", []))
        self.assertEqual((mode.start_offset, mode.end_offset), rows[2][0].span())
        truncated = src.rsplit(None, 1)[0]
        self.check_diagnostics(truncated, [
            ("semantic.directive.missing_argument", "error", gates.start_offset, len(truncated))
        ])

    def test_softchk_with_and_without_connectivity(self):
        src, (connect, *checks), rows = self.listing(_SOFTCHK, ("SCONNECT", _SOFTCHK, _SOFTCHK))
        upper, lower = rows[0]
        self.assertIsInstance(connect, ast.Connect)
        self.assertTrue(connect.soft and connect.layers == [upper[0], lower[0]])
        self.assertEqual((connect.via_layer, connect.link_name, connect.abut_also), (None, None, False))
        for i, word in enumerate(rows[0]):
            self.field(connect.layer_site(i), ast.LayerRef, word)
        for node, words, side in zip(checks, rows[1:], ("UPPER", "LOWER"), strict=True):
            layer, option = node.arguments
            self.field(layer, ast.LayerRef, words[0])
            self.field(option, ast.GeometryOption, words[1])
            self.assertEqual((layer.name, option.kind), (lower[0].upper(), side))

        self.check_diagnostics(src, [
            ("semantic.connect.unknown_layer", "error", *upper.span()),
            ("semantic.connect.unknown_layer", "error", *lower.span()),
            ("semantic.connect.upper_unconnected", "error", *upper.span()),
            *(("semantic.reference.undefined", "error", *row[0].span()) for row in rows[1:]),
        ])
        prefix = f"LAYER {upper[0]} 1\nLAYER {lower[0]} 2\nCONNECT {upper[0]}\n"
        self.check(prefix + src)
