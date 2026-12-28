"""Operand and diagnostic spans in the optional layout clone listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


LAYER = "LAYOUT CLONE BY LAYER"
POLYGON = "LAYOUT CLONE BY POLYGON"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLayoutClone(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        counts = {LAYER: [(2,)], POLYGON: [(5, 5, 5, 5), (9,)]}
        pages = dict(reference_pages(root, titles=set(counts)))
        for title, listings in counts.items():
            for index, (src, sizes) in enumerate(zip(pages[title], listings, strict=True), 1):
                with self.subTest(title=title, index=index):
                    tree, _ = self.trees(src)
                    tokens = [m for m in re.finditer(r"//[^\n]*|\S+", src) if not m[0].startswith("//")]
                    pos = 0
                    expected = []
                    for node, size in zip(tree.statements, sizes, strict=True):
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, title.split())
                        start = tokens[pos].start()
                        pos += len(node.keywords)
                        operands = tokens[pos:pos+size]
                        pos += size
                        self.assertEqual((node.start_offset, node.end_offset), (start, operands[-1].end()))
                        for field, token in zip(node.arguments, operands, strict=True):
                            self.assertEqual((field.start_offset, field.end_offset), token.span())
                            self.assertTrue(field.source_text == token[0])
                            if title == LAYER:
                                self.assertIsInstance(field, ast.LayerRef)
                                self.assertTrue(field.name == token[0].upper())
                                expected.append(("semantic.reference.undefined", "error", *token.span()))
                            else:
                                self.assertIsInstance(field, ast.NumberLiteral)
                                self.assertTrue(field.value == float(token[0]))
                        if title == POLYGON and index == 2:
                            # The first and third edges cross in this listing.
                            expected.append(("semantic.layout_clone.polygon", "error", *operands[0].span()))
                    self.assertEqual(pos, len(tokens))
                    self.check_diagnostics(src, expected)
