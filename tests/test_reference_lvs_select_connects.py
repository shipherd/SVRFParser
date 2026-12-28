"""Check complete connection selectors against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS RECON SELECT CONNECTS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsSelectConnects(CrossParserChecks):
    def test_selectors(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={TITLE}))
        # The first block provides context only, not a selector.
        for index in (2, 3, 4, 5):
            with self.subTest(block=index):
                src = pages[TITLE][index - 1]
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, TITLE.split())
                tokens = list(re.finditer(r'"[^"]*"|\w+|\[|\]', src))
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                mode, = node.arguments
                self.assertEqual((mode.start_offset, mode.end_offset), (tokens[4].start(), tokens[-1].end()))
                if index in (2, 3):
                    self.assertEqual(mode.kind, "BY")
                    group, = mode.arguments
                    self.assertIsInstance(group, ast.BracketExpr)
                    self.assertEqual((group.start_offset, group.end_offset), (tokens[5].start(), tokens[-1].end()))
                    layers = group.items[:2]
                    names = tokens[6:8]
                    self.assertEqual(len(group.items), index)
                    if index == 3:
                        via = group.items[2]
                        self.assertEqual(via.kind, "BY")
                        contact, = via.arguments
                        layers.append(contact)
                        names.append(tokens[9])
                else:
                    self.assertEqual(mode.kind, "BY LAYER")
                    layers, names = mode.arguments, tokens[6:]
                expected = []
                for layer, token in zip(layers, names, strict=True):
                    self.assertEqual((layer.start_offset, layer.end_offset), token.span())
                    if index == 5:
                        self.assertIsInstance(layer, ast.StringLiteral)
                        self.assertIn("*", layer.value)
                    else:
                        self.assertIsInstance(layer, ast.LayerRef)
                        self.assertEqual(layer.name, token[0].upper())
                        expected.append(("semantic.reference.undefined", "error", *token.span()))
                self.check_diagnostics(src, expected)
