"""Check the optional PEX UNMAP worked listing in place."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexUnmap(CrossParserChecks):
    def test_physical_layer_list(self):
        title = "PEX UNMAP"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={title}))[title]
        tokens = list(re.finditer(r"\S+", src))
        self.assertEqual(len(tokens), 4)
        self.assertEqual([t[0].upper() for t in tokens[:2]], title.split())
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
        for layer, token in zip(node.arguments, tokens[2:], strict=True):
            self.assertIsInstance(layer, ast.LayerRef)
            self.assertEqual(layer.name, token[0].upper())
            self.assertEqual(layer.source_text, token[0])
            self.assertEqual((layer.start_offset, layer.end_offset), token.span())
        # The listing references two layers without declaring either.
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *t.span()) for t in tokens[2:]])
        declarations = "".join(f"LAYER {t[0]} {i}\n" for i, t in enumerate(tokens[2:], 1))
        self.check(declarations + src)
