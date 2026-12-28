"""Check complete fracture-frequency listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexFrequency(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX FRACTURE FREQUENCY"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                self.check(src)
                rows = [re.findall(r"\S+", line.partition("//")[0]) for line in src.splitlines()]
                rows = [row for row in rows if row]
                self.assertTrue(rows)
                for node, row in zip(tree.statements, rows, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split()[:2])
                    self.assertEqual(node.keywords, [word.upper() for word in row[:2]])
                    *layers, option = node.arguments
                    for layer, word in zip(layers, row[2:-2], strict=True):
                        self.assertIsInstance(layer, ast.TraceName)
                        self.assertEqual((layer.name, layer.source_text), (word, word))
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, row[-2].upper())
                    value, = option.arguments
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual((value.source_text, value.value), (row[-1], float(row[-1])))
                    self.assertEqual((node.end_offset, option.end_offset), (value.end_offset, value.end_offset))
        self.assertEqual(len(blocks), 3)
