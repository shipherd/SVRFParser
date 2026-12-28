"""Verify complete supply listings directly from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


VALIDATE = {"PEX GROUND": (1,), "PEX POWER": (1,)}
DECKS = {**VALIDATE, "PEX GROUND LAYER": (1, 2)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexSupplies(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(range(1, len(blocks)+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    words = list(re.finditer(r"\S+", src))
                    head = title.split()
                    self.assertEqual([w[0].upper() for w in words[:len(head)]], head)
                    fields = words[len(head):]
                    self.assertEqual(len(fields), 2)
                    layers = title == "PEX GROUND LAYER"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head)
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    want = []
                    declarations = []
                    for j, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
                        self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                        self.assertEqual(arg.source_text, word[0])
                        if layers and index == 2 and j == 0:
                            self.assertEqual(word[0].upper(), "STRAY")
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), ("STRAY", []))
                        elif layers:
                            self.assertIsInstance(arg, ast.LayerRef)
                            self.assertEqual(arg.name, word[0].upper())
                            want.append(("semantic.reference.undefined", "error", *word.span()))
                            declarations.append(f"LAYER {word[0]} {71+j}\n")
                        else:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, word[0])
                    self.assertEqual(not want, index in VALIDATE.get(title, ()))
                    self.check_diagnostics(src, want)
                    if declarations:
                        self.check("".join(declarations) + src)
