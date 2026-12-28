"""Check complete resistance-layer listings from the optional reference in place."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


BAR = "PEX RESISTANCE BAR VIA"
OPEN = "PEX RESISTANCE OPEN LAYER"
DECKS = {BAR: (1, 2), OPEN: (2, 3)}
_WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexResistanceLayersTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            complete = tuple(i for i, src in enumerate(pages[title], 1) if "..." not in src)
            self.assertEqual(complete, indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    if title == OPEN and index == 2:
                        self.check_connections(src, tree)
                        continue
                    tokens = list(_WORD.finditer(src))
                    self.assertEqual(len(tokens), 7 if title == BAR and index == 2 else 5)
                    self.assertEqual([t[0].upper() for t in tokens[:4]], title.split())
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    for arg, token in zip(node.arguments, tokens[4:], strict=True):
                        self.check_layer(arg, token)
                    self.check_diagnostics(src, [("semantic.reference.undefined", "error", *t.span())
                                                 for t in tokens[4:]])
                    declarations = "".join(f"LAYER {t[0]} {i}\n" for i, t in enumerate(tokens[4:], 1))
                    self.check(declarations + src)

    def check_layer(self, layer, token):
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), (token[0].upper(), token[0]))
        self.assertEqual((layer.start_offset, layer.end_offset), token.span())

    def check_connections(self, src, tree):
        lines = list(re.finditer(r"[^\r\n]+", src))
        self.assertEqual(len(lines), 2)
        missing = []
        for node, line in zip(tree.statements, lines, strict=True):
            start, left, right, by, via = _WORD.finditer(src, *line.span())
            self.assertEqual((start[0].upper(), by[0].upper()), ("CONNECT", "BY"))
            self.assertIsInstance(node, ast.Connect)
            self.assertEqual((node.start_offset, node.end_offset), (start.start(), via.end()))
            self.assertFalse(node.soft)
            self.assertEqual(node.layers, [left[0].upper(), right[0].upper()])
            self.assertEqual(node.via_layer, via[0].upper())
            for i, token in enumerate((left, right)):
                self.check_layer(node.layer_site(i), token)
                missing.append(("semantic.connect.unknown_layer", "error", *token.span()))
            self.check_layer(node.via_site(), via)
            missing.append(("semantic.connect.unknown_via", "error", *via.span()))
        self.check_diagnostics(src, missing)
