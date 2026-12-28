"""Check pin order fields against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePinOrder(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX PIN ORDER"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 6)
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                tokens = list(re.finditer(r'"[^"]*"|\S+', src))
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual(node.keywords, [t.group().upper() for t in tokens[:3]])
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                source, *flags = node.arguments
                self.assertIsInstance(source, ast.GeometryOption)
                self.assertEqual(source.kind, tokens[3].group().upper())
                self.assertIn(source.kind, {"LAYOUT", "SOURCE", "FILE"})
                end = 4
                if source.kind == "FILE":
                    name, = source.arguments
                    word = tokens[end]
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual((name.start_offset, name.end_offset), word.span())
                    self.assertEqual((name.source_text, name.value), (word.group(), word.group()[1:-1]))
                    end += 1
                else:
                    self.assertEqual(source.arguments, [])
                self.assertEqual((source.start_offset, source.end_offset), (tokens[3].start(), tokens[end-1].end()))
                for flag, word in zip(flags, tokens[end:], strict=True):
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments), (word.group().upper(), []))
                    self.assertEqual((flag.start_offset, flag.end_offset), word.span())
