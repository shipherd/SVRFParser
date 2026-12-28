"""Verify inductance exclusions against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX IGNORE INDUCTANCE"
DECKS = {HEAD: (1,)}
VALIDATE = {}  # The listing references a layer defined outside the example.


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexIgnoreInductanceTests(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        blocks = pages[HEAD]
        self.assertEqual(tuple(range(1, len(blocks)+1)), DECKS[HEAD])
        for index in DECKS[HEAD]:
            with self.subTest(index=index):
                src = blocks[index-1]
                first, second, third, layer = re.finditer(r"\S+", src)
                self.assertEqual([t[0].upper() for t in (first, second, third)], HEAD.split())
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), (first.start(), layer.end()))
                arg, = node.arguments
                self.assertIsInstance(arg, ast.LayerRef)
                self.assertEqual(arg.name, layer[0].upper())
                self.assertEqual((arg.start_offset, arg.end_offset), layer.span())
                self.assertEqual(arg.source_text, layer[0])
                self.check_diagnostics(src, [("semantic.reference.undefined", "error", *layer.span())])
                self.check("LAYER " + layer[0] + " 41\n" + src)
