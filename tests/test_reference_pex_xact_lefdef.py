"""Check XACT LEFDEF listings against the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexXactLefdefTests(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX XACT LEFDEF"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        for index, (src, expected) in enumerate(zip(blocks, ("IGNORE", "DISTRIBUTE"), strict=True), 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                self.check(src)
                exclude, node = tree.statements
                tokens = list(re.finditer(r"\S+", src))
                self.assertEqual(len(tokens), 9)
                self.assertIsInstance(exclude, ast.Directive)
                self.assertEqual((exclude.start_offset, exclude.end_offset), (tokens[0].start(), tokens[3].end()))
                self.assertEqual([t[0].upper() for t in tokens[:3]], ["PEX", "EXTRACT", "EXCLUDE"])
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual(node.keywords, [t[0].upper() for t in tokens[4:7]])
                self.assertEqual((node.start_offset, node.end_offset), (tokens[4].start(), tokens[8].end()))
                mode, net = node.arguments
                self.assertIsInstance(mode, ast.GeometryOption)
                self.assertEqual((mode.kind, mode.arguments), (expected, []))
                self.assertEqual(mode.kind, tokens[7][0].upper())
                self.assertEqual((mode.start_offset, mode.end_offset), tokens[7].span())
                self.assertIsInstance(net, ast.TraceName)
                self.assertEqual((net.name, net.source_text), (tokens[3][0], tokens[8][0]))
                self.assertEqual((net.start_offset, net.end_offset), tokens[8].span())
