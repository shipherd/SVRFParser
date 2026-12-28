"""Check unmodified density listings from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_BLOCKS = {
    "PEX DENSITY ACTUAL": (1,),
    "PEX DENSITY CONTEXT": (1,),
    "PEX DENSITY ESTIMATE": (1,),
    "PEX DENSITY MODE": (2,),  # Block 1 does not exercise this selector.
    "PEX DENSITY WINDOW": tuple(range(1, 9)),
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexDensityTests(CrossParserChecks):
    def check_field(self, field, tokens, i):
        token = tokens[i]
        self.assertEqual(field.start_offset, token.start())
        i += 1
        if isinstance(field, ast.GeometryOption):
            self.assertEqual(field.kind, token[0].upper())
            for child in field.arguments:
                i = self.check_field(child, tokens, i)
        else:
            self.assertIsInstance(field, ast.NumberLiteral)
            self.assertEqual(field.value, float(token[0]))
        self.assertEqual(field.end_offset, tokens[i - 1].end())
        return i

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=_BLOCKS))
        for title, indices in _BLOCKS.items():
            selector = title.split()[-1]
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = pages[title][index - 1]
                    tree, _ = self.trees(src)
                    tokens = [t for t in re.finditer(r"//[^\n]*|\S+", src) if not t[0].startswith("//")]
                    self.assertEqual(len(tree.statements), 2 if selector == "MODE" else 1)
                    missing = []
                    i = 0
                    for node in tree.statements:
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, ["PEX", "DENSITY"])
                        self.assertEqual(node.start_offset, tokens[i].start())
                        self.assertEqual(node.keywords, [t[0].upper() for t in tokens[i:i+2]])
                        i += 2
                        options = node.arguments
                        if tokens[i][0].upper() != "MODE":
                            layer, *options = options
                            self.assertIsInstance(layer, ast.LayerRef)
                            self.assertEqual(layer.name, tokens[i][0].upper())
                            self.assertEqual((layer.start_offset, layer.end_offset), tokens[i].span())
                            missing.append(("semantic.reference.undefined", "error", *tokens[i].span()))
                            i += 1
                        self.assertTrue(options)
                        for option in options:
                            self.assertEqual(option.kind, selector)
                            i = self.check_field(option, tokens, i)
                        self.assertEqual(node.end_offset, tokens[i - 1].end())
                    self.assertEqual(i, len(tokens))
                    self.check_diagnostics(src, missing)
