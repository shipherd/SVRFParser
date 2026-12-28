"""Verify PEX MAP worked listings against their original operand spans."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX MAP"
VALID = (1, 2, 3, 4, 5, 7, 8, 10, 11, 12)
_TOKEN = re.compile(r"\w+|\(\w+\)")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexLayerMap(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 12)
        self.assertEqual(tuple(i for i, src in enumerate(blocks, 1)
                               if re.match(r"\s*PEX\s+MAP\b", src, re.I)), tuple(sorted((*VALID, 9))))
        for index in (*VALID, 9):
            with self.subTest(index=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                lines = list(re.finditer(r"[^\r\n]+", src))
                self.assertEqual(len(lines), 1 if index < 8 else 3 if index == 12 else 2)
                for node, line in zip(tree.statements, lines, strict=True):
                    tokens = list(_TOKEN.finditer(src, *line.span()))
                    self.assertEqual("".join(t[0] for t in tokens), "".join(line[0].split()))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual([t[0].upper() for t in tokens[:2]], node.keywords)
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    self.assertEqual(tokens[2][0].upper() == "SHORT", index == 7)
                    model = 3 if index == 7 else 2
                    for i, (arg, token) in enumerate(zip(node.arguments, tokens[2:], strict=True), 2):
                        self.assertEqual((arg.start_offset, arg.end_offset), token.span())
                        if i < model:
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), ("SHORT", []))
                        elif i == model:
                            self.assertIsInstance(arg, ast.TraceName)
                            self.assertEqual(arg.name, token[0])
                        elif token[0].startswith("("):
                            self.assertEqual(index, 12)
                            self.assertIsInstance(arg, ast.PercGroup)
                            marker, = arg.items
                            self.assertIsInstance(marker, ast.TraceName)
                            self.assertEqual(marker.name, token[0][1:-1])
                            self.assertEqual((marker.start_offset, marker.end_offset), (token.start()+1, token.end()-1))
                        else:
                            self.assertIsInstance(arg, ast.LayerRef)
                            self.assertEqual(arg.name, token[0].upper())
                    self.assertEqual(isinstance(node.arguments[-1], ast.PercGroup), index == 12)
                if index == 9:
                    self.check_diagnostics(src, [("semantic.pex.map_conflict", "error", *tokens[-1].span())])
                else:
                    self.check(src)
