"""Text and polygon examples, with reference fragments kept out of whole decks."""

from collections import Counter
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.modifiers import QuotedScalar
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


PORTS = ("PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON")
TOPICS = {*PORTS, "TEXT", "POLYGON", "LAYOUT TEXT", "LAYOUT POLYGON", "LAYOUT PROPERTY TEXT"}
_TOKEN = re.compile(r'"[^"\r\n]*"|[<>=]+|-|[^\s"=<>-]+|\S')
_GAP = re.compile(r"(?m)^[ \t]*\.\.\.[ \t]*(?=\r?$)")


def rows(src):
    """The worked statements each occupy one line. Retain absolute token offsets."""
    for line in re.finditer(r"[^\r\n]+", src):
        code = line[0].partition("//")[0]
        fields = list(_TOKEN.finditer(src, line.start(), line.start() + len(code)))
        if fields:
            yield fields


def scalar(field):
    word = field[0]
    if word.startswith('"'):
        return QuotedScalar(word[1:-1])
    if word.isdigit():
        return int(word)
    if re.fullmatch(r"\d*\.\d+", word):
        return float(word)
    return word.upper()


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceTextShapes(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles=TOPICS))
        cls.port_pre = dict(reference_pages(root, titles={PORTS[0]}, all_pre=True))[PORTS[0]]

    def assert_span(self, node, first, last=None):
        self.assertEqual((node.start_offset, node.end_offset),
                         (first.start(), (first if last is None else last).end()))

    def assert_operand(self, node, field):
        value = scalar(field)
        kind = {int: ast.NumberLiteral, str: ast.LayerRef, QuotedScalar: ast.StringLiteral}[type(value)]
        self.assertIsInstance(node, kind)
        self.assertEqual(node.name if kind is ast.LayerRef else node.value, value)
        self.assert_span(node, field)

    def assert_map_field(self, value, fields):
        if len(fields) == 1:
            self.assertIs(type(value), int)
            self.assertEqual(value, int(fields[0][0]))
        else:
            op, limit = fields
            constraint, = value
            self.assertIsInstance(constraint, ast.Constraint)
            self.assertEqual(constraint.op, op[0])
            self.assert_span(constraint, op, limit)
            self.assert_operand(constraint.value, limit)

    def assert_layer_map(self, node, fields):
        self.assertIsInstance(node, ast.LayerMap)
        words = [m[0].upper() for m in fields]
        split, = [i for i, w in enumerate(words) if w in {"TEXTTYPE", "DATATYPE"}]
        self.assertEqual(node.map_type, words[split])
        self.assert_map_field(node.gds_num, fields[2:split])
        self.assert_map_field(node.type_num, fields[split+1:-1])
        self.assertEqual(node.internal_num, int(words[-1]))
        self.assertIsNone(node.target_texttype)

    def assert_assignment(self, node, fields):
        name, _, left, op, right = fields
        self.assertIsInstance(node, ast.LayerAssignment)
        self.assertEqual(node.name, scalar(name))
        expr = node.expression
        self.assertIsInstance(expr, ast.BinaryOp)
        self.assertEqual(expr.op, op[0].upper())
        self.assert_span(expr, left, right)
        self.assert_operand(expr.left, left)
        self.assert_operand(expr.right, right)

    def assert_directive(self, node, head, fields):
        self.assertIsInstance(node, ast.Directive)
        keys = head.split()
        if head in {"TEXT LAYER", "LAYOUT PROPERTY TEXT"} or head in PORTS:
            self.assertEqual(node.keywords, keys)
            arg, = node.arguments
            field, = fields[len(keys):]
            self.assert_operand(arg, field)
        elif head == "PORT DEPTH":
            self.assertIn(fields[-1][0].upper(), {"ALL", "PRIMARY"})
            self.assertEqual(node.keywords, [m[0].upper() for m in fields])
            self.assertEqual(node.arguments, [])
        else:
            self.assertEqual(node.keywords, keys)
            words = iter(fields[len(keys):])
            for i, arg in enumerate(node.arguments):
                start = word = next(words)
                if word[0] == "-":
                    word = next(words)
                self.assert_span(arg, start, word)
                value = scalar(word)
                if isinstance(value, (int, float)):
                    self.assertIsInstance(arg, ast.NumberLiteral)
                    self.assertEqual(arg.value, -value if start is not word else value)
                elif isinstance(value, QuotedScalar):
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual(arg.value, value)
                elif head == "LAYOUT TEXT" and i != 3 or head == "LAYOUT POLYGON" and i == 6:
                    self.assertIsInstance(arg, ast.TraceName)
                    self.assertEqual(arg.name, word[0])
                else:
                    self.assertIsInstance(arg, ast.LayerRef)
                    self.assertEqual(arg.name, value)
            self.assertIsNone(next(words, None))
            if head == "LAYOUT POLYGON":
                self.assertEqual(len(node.arguments[1:-2]), 2 * int(fields[2][0]))

    def assert_attachment(self, node, fields):
        self.assertIsInstance(node, ast.Attach)
        layer, target = fields[1:]
        self.assertEqual((node.layer, node.net), (scalar(layer), scalar(target)))
        self.assert_span(node.layer_site(0), layer)
        self.assert_span(node.layer_site(1), target)

    def check_block(self, src, counts):
        tree, _ = self.trees(src)
        if os.getenv("SVRF_NATIVE_EXE"):
            formatted = SvrfPrinter().emit(tree)
            self.assertEqual(json.loads(self.native(formatted, "--strict", "--ast")),
                             json.loads(json.dumps(tree.to_dict(False))))

        seen = Counter()
        diagnostics = []
        heads = [h.split() for h in sorted(counts, key=len, reverse=True)]
        for node, fields in zip(tree.statements, rows(src), strict=True):
            self.assert_span(node, fields[0], fields[-1])
            words = [m[0].upper() for m in fields]
            if words[1] == "=":
                seen["assignment"] += 1
                self.assert_assignment(node, fields)
                continue
            head = next((" ".join(h) for h in heads if words[:len(h)] == h), None)
            self.assertIsNotNone(head, "Unexpected reference statement")
            seen[head] += 1
            if head == "LAYER":
                self.assertIsInstance(node, ast.LayerDef)
                name = scalar(fields[1])
                self.assertIs(type(node.name), type(name))
                self.assertEqual(node.name, name)
                self.assertEqual(node.numbers, [int(w) for w in words[2:]])
            elif head == "LAYER MAP":
                self.assert_layer_map(node, fields)
            elif head == "ATTACH":
                self.assert_attachment(node, fields)
                # The port snippets omit connectivity for each target.
                diagnostics.append(("semantic.attach.target_not_connected", "error", *fields[-1].span()))
            else:
                self.assert_directive(node, head, fields)
                if head == "LAYOUT POLYGON":
                    # The example names an input layer but omits its declaration.
                    diagnostics.append(("semantic.reference.undefined", "error", *fields[-2].span()))
                    self.check("LAYER " + fields[-2][0] + " 1\n" + src)
        self.assertEqual(seen, counts)
        self.check_diagnostics(src, diagnostics)

    def test_complete_examples(self):
        for title, index, counts in (
            ("TEXT", 1, {"TEXT": 2}),
            ("LAYOUT TEXT", 2, {"LAYER": 3, "LAYER MAP": 4, "LAYOUT TEXT": 3}),
            ("LAYOUT POLYGON", 1, {"LAYOUT POLYGON": 1}),
            ("LAYOUT PROPERTY TEXT", 1, {"LAYOUT PROPERTY TEXT": 1, "TEXT LAYER": 1}),
        ):
            with self.subTest(topic=title, block=index):
                # Only LAYOUT TEXT also has a typography adaptation below.
                self.assertEqual(len(self.pages[title]), index)
                self.check_block(self.pages[title][index-1], counts)

    def test_layout_text_with_typographic_minus_normalized(self):
        block = self.pages["LAYOUT TEXT"][0]
        self.assertRegex(block, r"\u2011\d")
        self.check_block(block.replace("\u2011", "-"), {"TEXT LAYER": 1, "LAYOUT TEXT": 1})

    def test_polygon_without_omission_markers(self):
        block, = self.pages["POLYGON"]
        src, omitted = _GAP.subn("", block)
        self.assertEqual(omitted, 3)
        self.check_block(src, {"LAYER": 5, "POLYGON": 1, "assignment": 2})

    def test_port_fragments_without_omission_markers(self):
        for title in PORTS:
            with self.subTest(topic=title):
                # The second marked block is output, not a rule deck.
                block, _ = self.pages[title]
                src, omitted = _GAP.subn("", block)
                self.assertEqual(omitted, 1)
                self.check_block(src, {"LAYER": 2, "TEXT LAYER": 1, title: 1,
                                       "PORT DEPTH": 1, "ATTACH": 1})

    def test_unmarked_port_rule_block(self):
        # The description pairs a rule block with a separate netlist.
        rule, _, *marked = self.port_pre
        self.assertEqual(marked, self.pages[PORTS[0]])
        self.check_block(rule, {"LAYER": 3, "TEXT LAYER": 1, "ATTACH": 2, PORTS[0]: 1})
