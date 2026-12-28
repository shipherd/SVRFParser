"""Check complete cell-specific filter decks from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CONFIGURE = "LVS CONFIGURE UNUSED FILTER"
APPLY = "LVS APPLY UNUSED FILTER"
LIST = "LVS CELL LIST"
GLOBAL = "LVS FILTER UNUSED OPTION"
DECKS = {CONFIGURE: (1, 2), APPLY: (1,)}
VALIDATE = DECKS


def _rows(src):
    # Locate the tokens independently of the parser, retaining absolute offsets.
    token = re.compile(r"\S+")
    for line in re.finditer(r"(?m)^[^\r\n]+", src):
        stop = line.start() + len(line[0].partition("//")[0])
        if row := list(token.finditer(src, line.start(), stop)):
            yield row


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsUnusedFilters(CrossParserChecks):
    def _span(self, src, node, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for pos, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (src.count("\n", 0, pos)+1, pos-src.rfind("\n", 0, pos)))

    def _name(self, src, arg, token):
        self.assertIsInstance(arg, ast.TraceName)
        self.assertTrue(arg.name == token[0])
        self._span(src, arg, *token.span())

    def test_complete_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        for title, indices in DECKS.items():
            self.assertEqual(len(pages[title]), len(indices))
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    rows = list(_rows(src))
                    count = 1 if title == APPLY else 3
                    heads = ([GLOBAL] if index == 2 else []) + ["HCELL"]*count + [CONFIGURE, APPLY, LIST]
                    for node, row, command in zip(tree.statements, rows, heads, strict=True):
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, command.split())
                        start = len(command.split())
                        self.assertEqual([t[0].upper() for t in row[:start]], command.split())
                        self._span(src, node, row[0].start(), row[-1].end())
                        tokens, args = row[start:], node.arguments
                        if command in ("HCELL", LIST):
                            self.assertEqual(len(tokens), 2 if command == "HCELL" else count+1)
                            for arg, token in zip(args, tokens, strict=True):
                                self._name(src, arg, token)
                        elif command == APPLY:
                            name, selector = args
                            first, cell, label, last = tokens
                            self._name(src, name, first)
                            self.assertIsInstance(selector, ast.GeometryOption)
                            self.assertEqual(selector.kind, "CELL LIST")
                            self.assertEqual([cell[0].upper(), label[0].upper()], selector.kind.split())
                            self._span(src, selector, cell.start(), last.end())
                            target, = selector.arguments
                            self._name(src, target, last)
                        else:
                            if command == CONFIGURE:
                                self._name(src, args[0], tokens[0])
                                args, tokens = args[1:], tokens[1:]
                                self.assertEqual(len(tokens), 2 if title == APPLY else 2-index)
                            else:
                                self.assertEqual(len(tokens), 1)
                            for arg, token in zip(args, tokens, strict=True):
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (token[0].upper(), []))
                                self._span(src, arg, *token.span())
                    self.assertTrue(rows[-3][4][0] == rows[-2][4][0])
                    self.assertTrue(rows[-2][-1][0] == rows[-1][3][0])
