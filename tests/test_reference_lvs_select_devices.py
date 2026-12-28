"""Check unmodified device selection listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS RECON ERC SELECT DEVICE"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsSelectDevices(CrossParserChecks):
    def test_worked_selection(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, TITLE.split())
        tokens = list(re.finditer(r"\S+", src))
        self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
        self.assertTrue(node.arguments)
        for field, token in zip(node.arguments, tokens[len(node.keywords):], strict=True):
            self.assertIsInstance(field, ast.GeometryOption)
            self.assertEqual((field.kind, field.arguments), (token[0].upper(), []))
            self.assertEqual((field.start_offset, field.end_offset), token.span())
