"""Check the complete optical layout examples from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutOptics(CrossParserChecks):
    def test_original_layer_declarations_and_uses(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {"LAYOUT PHOTONICS LAYER", "LAYOUT GRATING LAYER"}
        pages = dict(reference_pages(root, titles=titles))
        self.assertEqual(set(pages), titles)
        for title, blocks in pages.items():
            with self.subTest(topic=title, block=1):
                src, = blocks
                tree, _ = self.trees(src)
                self.check(src)
                declaration, directive = tree.statements
                first, name, number, *head, use = re.finditer(r"\S+", src)
                self.assertEqual(first[0].upper(), "LAYER")
                self.assertEqual([word[0].upper() for word in head], title.split())
                self.assertTrue(name[0] == use[0])
                self.assertIsInstance(declaration, ast.LayerDef)
                self.assertTrue(declaration.name == name[0].upper())
                self.assertEqual(declaration.numbers, [int(number[0])])
                self.assertIsInstance(directive, ast.Directive)
                self.assertEqual(directive.keywords, title.split())
                layer, = directive.arguments
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertTrue(layer.name == declaration.name)
                self.assertEqual((declaration.start_offset, declaration.end_offset), (first.start(), number.end()))
                self.assertEqual((directive.start_offset, directive.end_offset), (head[0].start(), use.end()))
                self.assertEqual((layer.start_offset, layer.end_offset), use.span())
