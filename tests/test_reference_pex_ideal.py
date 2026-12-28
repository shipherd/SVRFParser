"""Check the complete ideal-layer directives in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexIdealTests(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX IDEAL"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        indices = [i for i, src in enumerate(blocks, 1) if re.match(r"\s*PEX\s+IDEAL\b", src, re.I)]
        self.assertEqual(indices, [1, 3])
        for index in indices:
            with self.subTest(index=index):
                src = blocks[index-1]
                tokens = list(re.finditer(r"\S+", src))
                self.assertEqual(len(tokens), 3 if index == 1 else 4)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                for i, (field, token) in enumerate(zip(node.arguments, tokens[2:], strict=True)):
                    self.assertEqual((field.start_offset, field.end_offset), token.span())
                    self.assertEqual(field.source_text, token[0])
                    if i == 0:
                        self.assertIsInstance(field, ast.LayerRef)
                        self.assertEqual(field.name, token[0].upper())
                    else:
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual(field.value, float(token[0]))
                self.check_diagnostics(src, [("semantic.reference.undefined", "error", *tokens[2].span())])
                self.check(f"LAYER {tokens[2][0]} 51\n" + src)
