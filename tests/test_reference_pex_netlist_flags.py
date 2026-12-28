"""Check complete netlist flag statements against independent source positions."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CONNECTION = "PEX NETLIST CONNECTION SECTION"
UPPERCASE = "PEX NETLIST UPPERCASE"
DECKS = {CONNECTION: (1, 2), UPPERCASE: (1, 2, 3)}
VALIDATE = DECKS.copy()


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexNetlistFlags(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def test_inventory(self):
        self.assertEqual({k: len(v) for k, v in self.pages.items()}, {CONNECTION: 3, UPPERCASE: 3})
        for title, blocks in self.pages.items():
            rows = tuple(i for i, src in enumerate(blocks, 1) if re.search(r"(?im)^\s*PEX\s+NETLIST\b", src))
            self.assertEqual(rows, DECKS[title])

    def span(self, node, first, last):
        src, start, end = first.string, first.start(), last.end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for pos, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1 + src.count("\n", 0, pos), pos - src.rfind("\n", 0, pos)))

    def literal(self, option, token):
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.arguments), (token[0].upper(), []))
        self.span(option, token, token)

    def test_standalone_statements(self):
        for title, indices in DECKS.items():
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = self.pages[title][index-1]
                    tokens = list(re.finditer(r"\S+", src))
                    words = title.split()
                    self.assertEqual([m[0].upper() for m in tokens[:len(words)]], words)
                    fields = tokens[len(words):]
                    self.assertTrue(fields)
                    tree, _ = self.trees(src)
                    if index in VALIDATE[title]:
                        self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, words)
                    self.span(node, tokens[0], tokens[-1])
                    if title == CONNECTION:
                        self.assertIn(fields[0][0].upper(), {"YES", "NO"})
                        if len(fields) > 1:
                            self.assertEqual([m[0].upper() for m in fields], ["YES", "INST_LOC"])
                        for flag, token in zip(node.arguments, fields, strict=True):
                            self.literal(flag, token)
                    else:
                        keys = [m[0].upper() for m in fields[::2]]
                        self.assertEqual(keys, [k for k in ("KEYWORDS", "MODELNAMES", "PARAMETERS") if k in keys])
                        for group, key, mode in zip(node.arguments, fields[::2], fields[1::2], strict=True):
                            self.assertIsInstance(group, ast.GeometryOption)
                            self.assertEqual(group.kind, key[0].upper())
                            self.span(group, key, mode)
                            self.assertIn(mode[0].upper(), {"YES", "NO"})
                            switch, = group.arguments
                            self.literal(switch, mode)
