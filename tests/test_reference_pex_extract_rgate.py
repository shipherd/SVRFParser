"""Exercise complete gate-resistance listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX EXTRACT RGATE"
BLOCKS = (1, 3, 4, 5, 6, 7, 8, 10, 12, 13)
STANDALONE = (12, 13)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexExtractRgateTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 13)
        for index in BLOCKS:
            with self.subTest(index=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                if index in STANDALONE:
                    self.check(src)
                commands = [node for node in tree.statements
                            if isinstance(node, ast.Directive) and node.keywords == TITLE.split()]
                tokens = [m for m in re.finditer(r"//[^\n]*|\S+", src) if not m[0].startswith("//")]
                starts = [i for i in range(len(tokens)) if [m[0].upper() for m in tokens[i:i+3]] == TITLE.split()]
                self.assertEqual(len(starts), 2 if 3 <= index <= 8 else 1)
                for node, a, b in zip(commands, starts, starts[1:] + [len(tokens)], strict=True):
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[a].start(), tokens[b-1].end()))
                    self.check_operands(node, tokens[a+3:b])

    def check_operands(self, node, tokens):
        first, *options = node.arguments
        self.assertEqual((first.start_offset, first.end_offset), tokens[0].span())
        if tokens[0][0].upper() == "ALL":
            self.assertIsInstance(first, ast.GeometryOption)
            self.assertEqual((first.kind, first.arguments), ("ALL", []))
        else:
            self.assertIsInstance(first, ast.LayerRef)
            self.assertEqual((first.name, first.source_text), (tokens[0][0].upper(), tokens[0][0]))
        starts = [i for i, m in enumerate(tokens) if m[0].upper() in {"DELTA", "SINGLE", "DOUBLE", "VGDELTA"}]
        self.assertEqual(starts[:1], [1] if len(tokens) > 1 else [])
        for option, a, b in zip(options, starts, starts[1:] + [len(tokens)] if starts else [], strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual(option.kind, tokens[a][0].upper())
            self.assertEqual((option.start_offset, option.end_offset), (tokens[a].start(), tokens[b-1].end()))
            for child, token in zip(option.arguments, tokens[a+1:b], strict=True):
                self.assertEqual((child.start_offset, child.end_offset), token.span())
                self.assertEqual(child.source_text, token[0])
                if token[0].upper() in {"NO", "POSITIVE", "NEGATIVE"}:
                    self.assertIsInstance(child, ast.GeometryOption)
                    self.assertEqual((child.kind, child.arguments), (token[0].upper(), []))
                else:
                    self.assertIsInstance(child, ast.NumberLiteral)
                    self.assertEqual(child.value, float(token[0]))
