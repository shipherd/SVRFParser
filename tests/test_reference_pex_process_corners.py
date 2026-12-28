"""Check complete process-corner examples against their original tokens."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceProcessCorners(CrossParserChecks):
    def test_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={"PEX CORNER", "PEX XACT CORNER"}))
        src = pages["PEX CORNER"][0]
        tree, _ = self.trees(src)
        self.check(src)
        declaration, = tree.statements
        self.assertEqual(declaration.keywords, ["PEX", "CORNER"])
        words = list(re.finditer(r"\S+", src))
        for name, word in zip(declaration.arguments, words[2:], strict=True):
            self.assertIsInstance(name, ast.TraceName)
            self.assertEqual(name.name, word[0])
            self.assertEqual((name.start_offset, name.end_offset), word.span())

        for index, counts in ((2, (2, 1)), (3, (2, 1)), (4, (2,))):
            with self.subTest(index=index):
                src = pages["PEX XACT CORNER"][index-1]
                tree, _ = self.trees(src)
                self.check(src)
                lines = re.finditer(r"[^\r\n]+", src)
                for stmt, line, count in zip(tree.statements, lines, counts, strict=True):
                    tokens = list(re.compile(r"\S+").finditer(src, *line.span()))
                    self.assertEqual((stmt.start_offset, stmt.end_offset), (tokens[0].start(), tokens[-1].end()))
                    self.assertEqual(stmt.keywords, [t[0].upper() for t in tokens[:3]])
                    if stmt.keywords == ["PEX", "EXTRACT", "TEMPERATURE"]:
                        self.assertEqual(index, 3)
                        values = stmt.arguments
                    else:
                        self.assertEqual(stmt.keywords, ["PEX", "XACT", "CORNER"])
                        corner, *options, temps = stmt.arguments
                        self.assertEqual(corner.name, tokens[3][0])
                        self.assertEqual((corner.start_offset, corner.end_offset), tokens[3].span())
                        self.assertEqual([opt.kind for opt in options], ["DP"] if index == 4 else [])
                        if options:
                            for name, token in zip(options[0].arguments, tokens[5:7], strict=True):
                                self.assertEqual(name.name, token[0])
                                self.assertEqual((name.start_offset, name.end_offset), token.span())
                        self.assertEqual(temps.kind, "TEMPERATURE")
                        self.assertEqual(temps.start_offset, tokens[-count-1].start())
                        values = temps.arguments
                    for value, token in zip(values, tokens[-count:], strict=True):
                        self.assertEqual(value.value, int(token[0]))
                        self.assertEqual((value.start_offset, value.end_offset), token.span())
