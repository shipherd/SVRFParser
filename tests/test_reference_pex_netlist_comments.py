"""Check complete command listings, excluding auxiliary files and generated output."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


COMMENT = "PEX NETLIST COMMENT"
SIMPLE = "PEX NETLIST SIMPLE"
DECKS = {COMMENT: (1, 5, 7), SIMPLE: (1, 2)}
VALIDATE = DECKS
_WORD = re.compile(r'"([^"\r\n]*)"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceNetlistComments(CrossParserChecks):
    def check_string(self, value, word):
        self.assertIsInstance(value, ast.StringLiteral)
        self.assertIsNotNone(word[1])
        self.assertTrue(value.value == word[1], "Changed quoted operand")
        self.assertEqual((value.start_offset, value.end_offset), word.span())

    def check_fields(self, src, title):
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        words = list(_WORD.finditer(src))
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
        pos = 3
        for arg in node.arguments:
            if words[pos][1] is not None:
                self.check_string(arg, words[pos])
                pos += 1
                continue
            self.assertIsInstance(arg, ast.GeometryOption)
            self.assertEqual(arg.kind, words[pos][0].upper())
            start = words[pos].start()
            pos += 1
            count = len(words)-pos if arg.kind == "FILE" else int(arg.kind == "SEPARATOR")
            self.assertEqual(len(arg.arguments), count)
            for field in arg.arguments:
                self.check_string(field, words[pos])
                pos += 1
            self.assertEqual((arg.start_offset, arg.end_offset), (start, words[pos-1].end()))
        self.assertEqual(pos, len(words))

    def test_original_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=set(DECKS)))
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(i for i, src in enumerate(blocks, 1)
                                   if src.lstrip().upper().startswith(title)), indices)
            for i in indices:
                with self.subTest(title=title, block=i):
                    src = blocks[i-1]
                    self.check_fields(src, title)
                    if i in VALIDATE[title]:
                        self.check(src)
