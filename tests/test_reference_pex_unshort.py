"""Check complete unshorting directives in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TITLE = "PEX NETLIST UNSHORT DEVICE PINS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexUnshortTests(CrossParserChecks):
    def test_resistance_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (title, blocks), = reference_pages(root, titles={_TITLE})
        self.assertEqual(title, _TITLE)
        for index in (1, 3):
            with self.subTest(block=index):
                src = blocks[index-1]
                *words, operand = re.finditer(r"\S+", src)
                self.assertEqual([w[0].upper() for w in words], title.split())
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), operand.end()))
                value, = node.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.start_offset, value.end_offset), operand.span())
                self.assertEqual(value.value, float(operand[0]))
                self.assertGreater(value.value, 0)
