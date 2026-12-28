"""Check complete net summary listings from the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX REPORT NETSUMMARY"
DECKS = {HEAD: (1, 2)}
VALIDATE = {HEAD: (1, 2)}
_REPORT = re.compile(r"(?im)^[ \t]*PEX\s+REPORT\s+NETSUMMARY\b")
_TOKEN = re.compile(r'//[^\r\n]*|"[^"\r\n]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceNetSummary(CrossParserChecks):
    def position(self, src, node, first, last=None):
        start, end = first.start(), (last or first).end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for offset, observed in ((start, (node.line, node.col)), (end, (node.end_line, node.end_col))):
            self.assertEqual(observed, (1 + src.count("\n", 0, offset), offset - src.rfind("\n", 0, offset)))

    def literal(self, src, node, token, *, directory=False):
        self.position(src, node, token)
        raw = token[0]
        if directory or raw.startswith('"'):
            self.assertIsInstance(node, ast.StringLiteral)
            self.assertTrue(node.value == (raw[1:-1] if raw.startswith('"') else raw))
        else:
            self.assertIsInstance(node, ast.TraceName)
            self.assertTrue(node.name == raw)

    def flag(self, src, node, word):
        self.assertIsInstance(node, ast.GeometryOption)
        self.assertEqual((node.kind, node.arguments), (word[0].upper(), []))
        self.position(src, node, word)

    def test_complete_blocks(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        blocks = pages[HEAD]
        self.assertEqual(tuple(i for i, b in enumerate(blocks, 1) if _REPORT.search(b)), DECKS[HEAD])
        for index in DECKS[HEAD]:
            with self.subTest(index=index):
                src = blocks[index-1]
                rows = []
                for line in re.finditer(r"[^\r\n]+", src):
                    tokens = [w for w in _TOKEN.finditer(src, *line.span()) if not w[0].startswith("//")]
                    if tokens:
                        rows.append(tokens)
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), len(rows))
                reports = 0
                for node, words in zip(tree.statements, rows, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.position(src, node, words[0], words[-1])
                    head = [w[0].upper() for w in words[:3]]
                    self.assertEqual(node.keywords, head)
                    path, *options = node.arguments
                    if head == ["MASK", "SVDB", "DIRECTORY"]:
                        self.literal(src, path, words[3], directory=True)
                        for opt, word in zip(options, words[4:], strict=True):
                            self.flag(src, opt, word)
                        continue
                    self.assertEqual(head, HEAD.split())
                    reports += 1
                    self.literal(src, path, words[3])
                    i = 4
                    for choices in ({"FULL", "LOCAL", "ALL"}, {"SUMMARY", "DETAIL"}):
                        if i < len(words) and words[i][0].upper() in choices:
                            self.flag(src, options.pop(0), words[i])
                            i += 1
                    if i < len(words):
                        self.assertIn(words[i][0].upper(), {"LAYOUT", "SOURCE"})
                        selector = options.pop(0)
                        self.assertIsInstance(selector, ast.GeometryOption)
                        self.assertEqual(selector.kind, words[i][0].upper())
                        self.position(src, selector, words[i], words[-1])
                        self.assertGreater(len(words), i+1)
                        for net, word in zip(selector.arguments, words[i+1:], strict=True):
                            self.literal(src, net, word)
                    self.assertFalse(options)
                self.assertEqual(reports, 1)
                self.assertIn(index, VALIDATE[HEAD])
                self.check_diagnostics(src, [])
