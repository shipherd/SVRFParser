"""Check via reduction listings directly against the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CAP = "PEX REDUCE VIA CAPACITANCE"
RES = "PEX REDUCE VIA RESISTANCE"
DECKS = {CAP: (1, 2, 3), RES: (1, 2, 3, 4, 5, 6, 7, 8)}
VALIDATE = {CAP: (1, 3), RES: (1, 3, 6, 7, 8)}
_TOKEN = re.compile(r'"[^"]*"|\S+')
_MODES = {"STANDARD", "FLEXIBLE", "OFF"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexReduceViaTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            self.assertEqual(tuple(range(1, len(pages[title])+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    rows = [list(_TOKEN.finditer(src, *row.span())) for row in re.finditer(r"[^\r\n]+", src)
                            if row[0].strip() and not row[0].lstrip().startswith("//")]
                    declared, missing = set(), []
                    count = 0
                    for node, words in zip(tree.statements, rows, strict=True):
                        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                        if words[1][0] == "=":
                            self.assertIsInstance(node, ast.LayerAssignment)
                            self.assertEqual(node.name, words[0][0].upper())
                            declared.add(words[0][0].upper())
                            expr = node.expression
                            self.assertIsInstance(expr, ast.BinaryOp)
                            self.assertEqual(expr.op, words[3][0].upper())
                            for ref, token in ((expr.left, words[2]), (expr.right, words[4])):
                                self.check_layer(ref, token)
                                missing.append(token)
                        elif words[0][0].upper() == "LVS":
                            self.assertIsInstance(node, ast.Directive)
                            self.assertEqual(node.keywords, [t[0].upper() for t in words[:3]])
                            self.check_nets(node.arguments, words[3:])
                        else:
                            count += 1
                            self.check_row(node, words, title, declared, missing)
                    self.assertEqual(count, {2: 2, 5: 3}.get(index, 1) if title == RES else 1)
                    self.assertEqual(not missing, index in VALIDATE[title])
                    self.check_diagnostics(src, [("semantic.reference.undefined", "error", *token.span())
                                                 for token in missing])

    def check_nets(self, nets, words):
        self.assertTrue(nets)
        for net, token in zip(nets, words, strict=True):
            self.assertEqual((net.start_offset, net.end_offset), token.span())
            if token[0].startswith('"'):
                self.assertIsInstance(net, ast.StringLiteral)
                self.assertEqual(net.value, token[0][1:-1])
            else:
                self.assertIsInstance(net, ast.TraceName)
                self.assertEqual(net.name, token[0])

    def check_layer(self, ref, token):
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text), (token[0].upper(), token[0]))
        self.assertEqual((ref.start_offset, ref.end_offset), token.span())

    def check_row(self, node, words, title, declared, missing):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual(node.keywords, [t[0].upper() for t in words[:4]])
        layers = 0 if words[4][0].upper() in _MODES else 2
        for ref, token in zip(node.arguments[:layers], words[4:4+layers], strict=True):
            self.check_layer(ref, token)
            if token[0].upper() not in declared:
                missing.append(token)
        i = 4 + layers
        self.assertIn(words[i][0].upper(), _MODES)
        for option in node.arguments[layers:]:
            self.assertIsInstance(option, ast.GeometryOption)
            start = words[i].start()
            key = words[i][0].upper()
            i += 1
            if key in {"COUNT", "DISTANCE", "MINSTEP"}:
                token = words[i]
                i += 1
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(token[0]))
                self.assertEqual((value.start_offset, value.end_offset), token.span())
            elif key == "BY":
                self.assertEqual(words[i][0].upper(), "NET")
                key = "BY NET"
                i += 1
                self.check_nets(option.arguments, words[i:])
                i = len(words)
            else:
                self.assertIn(key, _MODES | {"POWERNETS", "GROUNDNETS"})
                self.assertEqual(option.arguments, [])
            self.assertEqual(option.kind, key)
            self.assertEqual((option.start_offset, option.end_offset), (start, words[i-1].end()))
        self.assertEqual(i, len(words))
