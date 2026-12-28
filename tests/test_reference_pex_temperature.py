"""Check complete temperature listings against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexTemperatureTests(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX EXTRACT TEMPERATURE"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 3)
        for index, src in enumerate(blocks, 1):
            with self.subTest(index=index):
                self.check(src)
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 3 if index == 1 else 1)
                node = tree.statements[0]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                tokens = list(re.finditer(r"\S+", src.splitlines()[0].partition("//")[0]))
                self.assertEqual([m[0].upper() for m in tokens[:3]], node.keywords)
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                values, operands = node.arguments, tokens[3:]
                if index == 2:
                    nominal, option = values
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, operands[1][0].upper()), ("RANGE", "RANGE"))
                    self.assertEqual((option.start_offset, option.end_offset), (operands[1].start(), operands[-1].end()))
                    self.assertEqual(len(option.arguments), 3)
                    values = [nominal, *option.arguments]
                    operands = [operands[0], *operands[2:]]
                else:
                    self.assertEqual(len(values), 1 if index == 1 else 2)
                for value, token in zip(values, operands, strict=True):
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual((value.start_offset, value.end_offset), token.span())
                    self.assertEqual((value.source_text, value.value), (token[0], float(token[0])))
