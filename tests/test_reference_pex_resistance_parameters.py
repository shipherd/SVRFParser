"""Check the resistance parameter listings directly from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


BASE = "PEX RESISTANCE PARAMETERS"
RSH = BASE + " ... RSH"
TRIM = BASE + " ... TRIM_VIAS"
BLOCKS = {BASE: (1, 2, 3, 6, 8), RSH: (1,), TRIM: (1, 2)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexResistanceParametersTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=BLOCKS))
        self.assertEqual(set(pages), set(BLOCKS))
        for title, indices in BLOCKS.items():
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index - 1]
                    tree, _ = self.trees(src)
                    node = tree.statements[-1]
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, BASE.split())
                    start = re.search(r"\bPEX\s+RESISTANCE\s+PARAMETERS\b", src, re.I)
                    self.assertIsNotNone(start)
                    tokens = [m for m in re.compile(r"//[^\n]*|\S+").finditer(src, start.end())
                              if not m[0].startswith("//")]
                    self.assertEqual((node.start_offset, node.end_offset), (start.start(), tokens[-1].end()))
                    count = 2 if title != BASE or index == 2 else 1
                    layers, options = node.arguments[:count], node.arguments[count:]
                    for layer, token in zip(layers, tokens[:count], strict=True):
                        self.assertIsInstance(layer, ast.LayerRef)
                        self.assertEqual((layer.start_offset, layer.end_offset), token.span())
                        self.assertEqual(layer.name, token[0].upper())
                    if title == RSH:
                        self.assertEqual([o.kind for o in options], ["RSH", "MAXLENGTH", "MAXAREA"])
                        self.assertGreater(options[-1].line, options[0].line)
                    for opt, key, value in zip(options, tokens[count::2], tokens[count+1::2], strict=True):
                        self.assertIsInstance(opt, ast.GeometryOption)
                        self.assertEqual(opt.kind, key[0].upper())
                        self.assertEqual((opt.start_offset, opt.end_offset), (key.start(), value.end()))
                        child, = opt.arguments
                        self.assertEqual((child.start_offset, child.end_offset), value.span())
                        if title == TRIM:
                            self.assertEqual(opt.kind, "TRIM_VIAS")
                            self.assertIsInstance(child, ast.GeometryOption)
                            self.assertEqual((child.kind, child.arguments), (value[0].upper(), []))
                        else:
                            self.assertIsInstance(child, ast.NumberLiteral)
                            self.assertEqual(child.value, float(value[0]))
                    self.check_diagnostics(src, [("semantic.reference.undefined", "error", *t.span())
                                                 for t in tokens[:count]])
