"""Check layer replacement fields against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX REPLACE"
DECKS = {TITLE: (1, 2, 3, 4)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexReplace(CrossParserChecks):
    def test_rule_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(tuple(i for i, s in enumerate(blocks, 1) if s.lstrip().upper().startswith(TITLE)),
                         DECKS[TITLE])
        for index in DECKS[TITLE]:
            with self.subTest(index=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                expected = []
                self.assertEqual(len(tree.statements), 2 if index == 2 else 1)
                for node, row in zip(tree.statements, re.finditer(r"[^\r\n]+", src), strict=True):
                    words = list(re.compile(r"\S+").finditer(src, *row.span()))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    self.assertEqual(len(node.arguments), 3 if index == 4 else 2)
                    for arg, word in zip(node.arguments, words[2:], strict=True):
                        self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                        if word[0].upper() == "INSIDE":
                            self.assertTrue(arg.structurally_equal(ast.GeometryOption("INSIDE", [])))
                        else:
                            self.assertTrue(arg.structurally_equal(ast.LayerRef(word[0].upper())))
                            expected.append(("semantic.reference.undefined", "error", *word.span()))
                    role = "conductor_layer" if index == 4 else "lvs_layer"
                    expected.append(("semantic.pex." + role, "error", *words[-2].span()))
                    expected.append(("semantic.pex.physical_layer", "error", *words[-1].span()))
                self.check_diagnostics(src, expected)
