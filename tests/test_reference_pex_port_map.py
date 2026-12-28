"""Verify the complete mapping in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_port_map
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexPortMapTests(CrossParserChecks):
    def test_complete_listing(self):
        title = "PEX DEF PORT MAP"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        # The first block is external design data, not SVRF.
        indices = tuple(i for i, src in enumerate(blocks, 1) if re.match(r"\s*PEX\b", src, re.I))
        self.assertEqual(indices, (2,))
        src = blocks[indices[0]-1]
        tokens = list(re.finditer(r"\S+", src))
        self.assertEqual([t[0].upper() for t in tokens[:-2]], title.split())
        pin, layer = tokens[-2:]
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), layer.end()))
        expected = (("literal", pin, ast.TraceName(pin[0])), ("layer", layer, ast.LayerRef(layer[0].upper())))
        for (role, arg), (want, token, value) in zip(pex_port_map.fields(node), expected, strict=True):
            self.assertEqual(role, want)
            self.assertTrue(arg.structurally_equal(value))
            self.assertEqual((arg.start_offset, arg.end_offset), token.span())
            self.assertEqual(arg.source_text, token[0])
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *layer.span())])
        self.check_diagnostics(src, [("semantic.reference.undefined", "warning", *layer.span())], strict=False)
        self.check(f"LAYER {layer[0]} 77\n" + src)
