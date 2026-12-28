"""Check each complete base-cell and base-layer reference listing in place."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLayoutBase(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        expected = {
            "LAYOUT BASE CELL": (ast.TraceName, ast.StringLiteral),
            "LAYOUT BASE LAYER": (ast.LayerRef,) * 3,
        }
        pages = dict(reference_pages(root, titles=expected))
        for title, kinds in expected.items():
            with self.subTest(title=title, listing=1):
                src, = pages[title]
                fields = [m for m in re.finditer(r'//[^\r\n]*|"([^"\r\n]*)"|\S+', src)
                          if not m[0].startswith("//")]
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertTrue(node.keywords == [m[0].upper() for m in fields[:3]])
                self.assertEqual((node.start_offset, node.end_offset), (fields[0].start(), fields[-1].end()))
                diagnostics = []
                definitions = []
                for i, (arg, kind, m) in enumerate(zip(node.arguments, kinds, fields[3:], strict=True), 1):
                    self.assertIs(type(arg), kind)
                    self.assertEqual((arg.start_offset, arg.end_offset), m.span())
                    self.assertTrue(arg.source_text == m[0])
                    if kind is ast.StringLiteral:
                        self.assertTrue(arg.value == m[1])
                    elif kind is ast.TraceName:
                        self.assertTrue(arg.name == m[0])
                    else:
                        self.assertTrue(arg.name == m[0].upper())
                        diagnostics.append(("semantic.reference.undefined", "error", *m.span()))
                        definitions.append(f"LAYER {m[0]} {i}\n")
                self.check_diagnostics(src, diagnostics)
                if definitions:
                    self.check("".join(definitions) + src)
