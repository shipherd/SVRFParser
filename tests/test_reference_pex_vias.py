"""Check complete rule blocks from the optional local PEX reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {"PEX DEF MAP": (1,), "PEX MAP REQUIRED": (1, 2), "PEX REPLACE VIANAME": (1,)}
VALIDATE = {"PEX MAP REQUIRED": (2,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexVias(CrossParserChecks):
    def test_complete_rule_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=set(DECKS)))
        for title, indices in DECKS.items():
            blocks = pages[title]
            # The other listings are diagnostics or netlist output.
            self.assertEqual(tuple(i for i, s in enumerate(blocks, 1) if re.match(r"\s*(?:LVS|PEX)\b", s)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    tree, _ = self.trees(src)
                    lines = re.finditer(r"[^\r\n]+", src)
                    count = 0
                    for node, line in zip(tree.statements, lines, strict=True):
                        words = list(re.compile(r"\S+").finditer(src, *line.span()))
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                        if [w[0].upper() for w in words[:3]] != title.split():
                            self.assertIn([w[0].upper() for w in words[:2]], (["LVS", "DB"], ["PEX", "MAP"]))
                            continue
                        count += 1
                        self.assertEqual(node.keywords, title.split())
                        for i, (arg, word) in enumerate(zip(node.arguments, words[3:], strict=True)):
                            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                            external = i == 0 and title == "PEX DEF MAP"
                            self.assertIsInstance(arg, ast.TraceName if external else ast.LayerRef)
                            self.assertTrue(arg.name == (word[0] if external else word[0].upper()))
                    if index in VALIDATE.get(title, ()):
                        self.assertEqual(count, 0)
                        self.check(src)
                    else:
                        self.assertEqual(count, 1 if title == "PEX REPLACE VIANAME" else 2)
