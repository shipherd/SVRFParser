"""Check complete worked decks from the optional EMIR_RES reference page."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_emir
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX NETLIST EMIR_RES"
DECKS = {TITLE: (1, 3, 5, 7, 9, 11)}
VALIDATE = {TITLE: (1, 3, 7, 11)}
_TOKEN = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexEmirTests(CrossParserChecks):
    def check_site(self, src, node, first, last=None):
        start, end = first.start(), (last or first).end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual(node.source_text, src[start:end])
        self.assertEqual((node.line, node.col), (1 + src.count("\n", 0, start), start - src.rfind("\n", 0, start)))
        self.assertEqual((node.end_line, node.end_col), (1 + src.count("\n", 0, end), end - src.rfind("\n", 0, end)))

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(len(blocks), 12)
        self.assertEqual(tuple(i for i, src in enumerate(blocks, 1) if not src.lstrip().startswith("...")),
                         DECKS[TITLE])
        for index in DECKS[TITLE]:
            with self.subTest(index=index):
                src = blocks[index-1]
                rows = list(re.finditer(r"[^\r\n]+", src))
                count = {5: 1, 9: 2}.get(index, 0)
                self.assertEqual(len(rows), 2 * count or 1)
                tree, _ = self.trees(src)
                diagnostics = []
                targets = []
                for i, (row, node) in enumerate(zip(rows, tree.statements, strict=True)):
                    tokens = list(_TOKEN.finditer(src, *row.span()))
                    self.check_site(src, node, tokens[0], tokens[-1])
                    if i < count:
                        target, eq, left, op, right = tokens
                        self.assertIsInstance(node, ast.LayerAssignment)
                        self.assertEqual((node.name, eq[0]), (target[0].upper(), "="))
                        targets.append(target[0].upper())
                        expr = node.expression
                        self.assertIsInstance(expr, ast.BinaryOp)
                        self.assertEqual(expr.op, op[0].upper())
                        self.check_site(src, expr, left, right)
                        for field, word in ((expr.left, left), (expr.right, right)):
                            self.check_site(src, field, word)
                            self.assertIsInstance(field, ast.LayerRef)
                            self.assertEqual(field.name, word[0].upper())
                            diagnostics.append(("semantic.reference.undefined", "error", *word.span()))
                        continue
                    self.assertIsInstance(node, ast.Directive)
                    head = ["PEX", "IGNORE", "RESISTANCE"] if count else (
                        ["PEX", "XCELL"] if index == 1 else TITLE.split())
                    self.assertEqual(node.keywords, head)
                    self.assertEqual([t[0].upper() for t in tokens[:len(head)]], head)
                    fields = tokens[len(head):]
                    self.assertEqual(len(fields), 4 if index == 1 else 1)
                    for j, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
                        self.check_site(src, arg, word)
                        if count:
                            self.assertIsInstance(arg, ast.LayerRef)
                            self.assertEqual(arg.name, targets[i-count])
                            self.assertEqual(arg.name, word[0].upper())
                        elif index == 11 or index == 1 and j == 0:
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual((word[0][0], word[0][-1]), ('"', '"'))
                            self.assertEqual(arg.value, word[0][1:-1])
                            self.assertIn("*", arg.value)
                        else:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
                            if index != 1:
                                self.assertEqual(arg.kind, "ALL")
                    if head == TITLE.split():
                        self.assertEqual(list(pex_emir.fields(node)), [("literal", node.arguments[0])])
                self.assertEqual(not diagnostics, index in VALIDATE[TITLE])
                self.check_diagnostics(src, diagnostics)
