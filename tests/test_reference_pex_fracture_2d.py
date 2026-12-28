"""Check unmodified marker directives from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


FRACTURE = "PEX FRACTURE_2D"
IGNORE = "PEX IGNORE RESISTANCE MARKER"
DECKS = {FRACTURE: (2,), IGNORE: (1, 2, 3, 4, 5)}
VALIDATE = {IGNORE: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexFracture2D(CrossParserChecks):
    def test_topic_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        for title, indices in DECKS.items():
            blocks = pages[title]
            pattern = re.compile(r"\b" + r"\s+".join(title.split()) + r"\b", re.I)
            self.assertEqual(tuple(i for i, b in enumerate(blocks, 1) if pattern.search(b)), indices)
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = blocks[index - 1]
                    tree, _ = self.trees(src)
                    node, = (n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == title.split())
                    match = pattern.search(src)
                    fields = list(re.compile(r"\w+").finditer(src, match.end()))
                    self.assertEqual((node.start_offset, node.end_offset), (match.start(), fields[-1].end()))
                    self.assertIsInstance(node.arguments[-1], ast.LayerRef)
                    self.check_fields(node.arguments, fields)
                    self.assertFalse(fields)
                    if index in VALIDATE.get(title, ()):
                        self.check(src)
                    else:
                        args = node.arguments if title == FRACTURE else node.arguments[-1:]
                        want = [("semantic.reference.undefined", "error", a.start_offset, a.end_offset) for a in args]
                        if title == IGNORE:
                            marker = args[-1]
                            want.append(("semantic.pex.marker_layer", "error", marker.start_offset, marker.end_offset))
                        self.check_diagnostics(src, want)

    def check_fields(self, args, fields, *, via_name=False):
        for arg in args:
            word = fields.pop(0)
            self.assertEqual(arg.start_offset, word.start())
            if word[0].upper() in {"VIA", "VIANAME"}:
                self.assertIsInstance(arg, ast.GeometryOption)
                self.assertEqual(arg.kind, word[0].upper())
                if arg.kind == "VIA":
                    self.assertEqual(len(arg.arguments), 2 + int(fields[2][0].upper() == "VIANAME"))
                else:
                    self.assertEqual(len(arg.arguments), 1)
                self.check_fields(arg.arguments, fields, via_name=arg.kind == "VIANAME")
                self.assertEqual(arg.end_offset, arg.arguments[-1].end_offset)
            else:
                self.assertIsInstance(arg, ast.TraceName if via_name else ast.LayerRef)
                self.assertEqual(arg.name, word[0] if via_name else word[0].upper())
                self.assertEqual(arg.end_offset, word.end())
