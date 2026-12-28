"""Direct coverage of the optional local fill-model listing."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX FILL MODEL"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexFillModelTests(CrossParserChecks):
    def test_layer_model(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={HEAD}))
        src = pages[HEAD][0]
        tokens = list(re.finditer(r"\S+", src))
        self.assertEqual(len(tokens), 8)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual(node.keywords, [t[0].upper() for t in tokens[:3]])
        self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
        layer, *values = node.arguments
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual(layer.name, tokens[3][0].upper())
        self.assertEqual((layer.start_offset, layer.end_offset), tokens[3].span())
        for field, token in zip(values, tokens[4:], strict=True):
            self.assertIsInstance(field, ast.NumberLiteral)
            self.assertEqual(field.value, float(token[0]))
            self.assertEqual((field.start_offset, field.end_offset), token.span())
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *tokens[3].span())])
