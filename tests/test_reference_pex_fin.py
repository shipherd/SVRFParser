"""Check complete fin and layer-equivalence listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_fin
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {"PEX FIN": (1,), "PEX ELAYER": (1,)}
VALIDATE = {}  # Both listings rely on layer declarations outside the block.


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexFinTests(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            self.assertEqual(tuple(range(1, len(pages[title])+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    tokens = list(re.finditer(r"\S+", src))
                    tagged = title == "PEX ELAYER"
                    self.assertEqual(len(tokens), 6 if tagged else 3)
                    self.assertEqual([m[0].upper() for m in tokens[:2]], title.split())
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    for i, ((role, arg), token) in enumerate(zip(pex_fin.fields(node), tokens[2:], strict=True)):
                        literal = tagged and i == 0
                        self.assertIsInstance(arg, ast.TraceName if literal else ast.LayerRef)
                        self.assertEqual(arg.name, token[0] if literal else token[0].upper())
                        self.assertEqual(role, "literal" if literal else "layer")
                        self.assertEqual((arg.start_offset, arg.end_offset), token.span())
                        self.assertEqual(arg.source_text, token[0])
                    layers = tokens[3 if tagged else 2:]
                    self.check_diagnostics(src, [("semantic.reference.undefined", "error", *m.span()) for m in layers])
                    declarations = "".join(f"LAYER {m[0]} {i}\n" for i, m in enumerate(layers, 61))
                    self.check(declarations + src)
