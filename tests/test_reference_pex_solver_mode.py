"""Check complete fieldsolver mode listings against the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX FIELDSOLVER MODE"
_COUNTS = {1: 1, 2: 2, 3: 1, 5: 2, 7: 2, 9: 1, 10: 2}
_START = re.compile(r"(?im)^[ \t]*(PEX\b)")
_FIELD = re.compile(r'"[^"]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexSolverModeTests(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        self.assertEqual(len(blocks), 10)
        for index, count in _COUNTS.items():
            with self.subTest(block=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), count)
                starts = [m.start(1) for m in _START.finditer(src)]
                expected = []
                for node, start, end in zip(tree.statements, starts, starts[1:] + [len(src)], strict=True):
                    tokens = list(_FIELD.finditer(src, start, end))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.start_offset, node.end_offset), (start, tokens[-1].end()))
                    if index in (5, 7) and start == starts[0]:
                        self.assertEqual([t[0].upper() for t in tokens[:2]], ["PEX", "EXTRACT"])
                        self.assertNotEqual(node.keywords, TITLE.split())
                        continue
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual([t[0].upper() for t in tokens[:3]], node.keywords)
                    for field, token in zip(node.arguments, tokens[3:], strict=True):
                        self.assertEqual((field.start_offset, field.end_offset), token.span())
                        self.assertTrue(field.source_text == token[0])
                        if token[0].isdigit():
                            self.assertIsInstance(field, ast.NumberLiteral)
                            self.assertEqual(field.value, int(token[0]))
                        elif token[0].startswith('"'):
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertTrue(field.value == token[0][1:-1])
                        elif token[0].upper() in {"NETS", "EXCLUDE_NETS", "LAYERS", "SOURCENAMES", "RECURSIVE"}:
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (token[0].upper(), []))
                        elif index == 10:
                            self.assertIsInstance(field, ast.LayerRef)
                            self.assertTrue(field.name == token[0].upper())
                            expected.append(("semantic.reference.undefined", "error", *token.span()))
                        else:
                            self.assertEqual(index, 3)
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertTrue(field.name == token[0])
                    if index == 9:
                        self.assertEqual(sum(isinstance(f, ast.StringLiteral) for f in node.arguments), 3)
                        self.assertGreater(node.arguments[-1].line, node.line)
                self.assertEqual(len(expected), 3 if index == 10 else 0)
                self.check_diagnostics(src, expected)
