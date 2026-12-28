"""Check complete bias statements in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_bias
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX BIAS PREFERRED DIRECTION"
DECKS = {TITLE: (1, 2, 3), "PEX EXTRACT ENCLOSURE": (3,)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexBiasTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        prefix = re.compile(r"\s*" + r"\s+".join(TITLE.split()) + r"\b", re.I)
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(i for i, src in enumerate(blocks, 1) if prefix.match(src)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index - 1]
                    words = list(re.finditer(r"\S+", src))
                    reference = title == TITLE and index in (2, 3)
                    self.assertEqual(len(words), 7 if reference else 6)
                    kind = "REFERENCE" if reference else "HORIZONTAL"
                    self.assertEqual(words[4][0].upper(), kind)
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    option, target = node.arguments
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, kind)
                    self.assertEqual((option.start_offset, option.end_offset), (words[4].start(), words[-2].end()))
                    self.assertEqual(len(option.arguments), int(reference))
                    names = [*option.arguments, target]
                    self.assertEqual(list(pex_bias.fields(node)), [("literal", name) for name in names])
                    for name, token in zip(names, words[5:], strict=True):
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual(name.name, token[0])
                        self.assertEqual((name.start_offset, name.end_offset), token.span())
