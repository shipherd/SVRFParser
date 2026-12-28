"""Optional operand and source-span checks against the local PERC PROPERTY listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PERC PROPERTY"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePercProperty(CrossParserChecks):
    def assert_site(self, src, node, first, last=None):
        begin, end = first.start(), (last or first).end()
        self.assertEqual((node.start_offset, node.end_offset), (begin, end))
        self.assertEqual(node.source_text, src[begin:end])

    def assert_name(self, src, node, token):
        self.assertIsInstance(node, ast.TraceName)
        self.assertEqual(node.name, token.group())
        self.assert_site(src, node, token)

    def test_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={HEAD}))
        blocks = pages[HEAD]
        self.assertEqual(len(blocks), 4)
        rows = re.compile(r"^[ \t]*PERC\s+PROPERTY\b.*$", re.I | re.M)
        tokens = re.compile(r"[\w.]+|[^\s]")
        for index, src in enumerate(blocks):
            with self.subTest(index=index):
                tree, _ = self.trees(src)
                self.check(src)
                self.assertEqual(len(tree.statements), (1, 2, 1, 1)[index])
                for line, (node, row) in enumerate(zip(tree.statements, rows.finditer(src), strict=True)):
                    words = list(tokens.finditer(src, row.start(), row.end()))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assert_site(src, node, words[0], words[-1])
                    args = iter(node.arguments)
                    if index == 2:
                        mode = next(args)
                        self.assertIsInstance(mode, ast.GeometryOption)
                        self.assertEqual((mode.kind, mode.arguments), ("STRING", []))
                        self.assertEqual(words[2].group().upper(), mode.kind)
                        self.assert_site(src, mode, words[2])
                    start = 3 if index == 2 else 2
                    selector = next(args)
                    self.assertIsInstance(selector, ast.DeviceSelector)
                    self.assert_name(src, selector.component_type, words[start])
                    end = start + 1
                    if (index, line) == (1, 1):
                        self.assertEqual((words[end].group(), words[end+2].group()), ("(", ")"))
                        self.assert_name(src, selector.component_subtype, words[end+1])
                        end += 3
                    else:
                        self.assertIsNone(selector.component_subtype)
                    self.assert_site(src, selector, words[start], words[end-1])
                    if index != 3:
                        self.assertEqual(len(words) - end, 2)
                        for prop, word in zip(args, words[end:], strict=True):
                            self.assert_name(src, prop, word)
                        continue
                    block, = args
                    opening, key, prop, number, closing = words[end:]
                    self.assertEqual((opening.group(), key.group().upper(), closing.group()), ("[", "TOLERANCE", "]"))
                    self.assertIsInstance(block, ast.BracketExpr)
                    self.assert_site(src, block, opening, closing)
                    option, = block.items
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, "TOLERANCE")
                    self.assert_site(src, option, key, number)
                    name, value = option.arguments
                    self.assert_name(src, name, prop)
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual(value.value, float(number.group()))
                    self.assert_site(src, value, number)
