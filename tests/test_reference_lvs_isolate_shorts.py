"""Verify complete short isolation statements in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsIsolateShorts(CrossParserChecks):
    def test_complete_listings(self):
        title = "LVS ISOLATE SHORTS"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        for index in (1, 2, 3, 5, 6):
            with self.subTest(block=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                parts = list(re.finditer(r'"[^"]*"|\S+', src))
                self.assertEqual((node.start_offset, node.end_offset), (parts[0].start(), parts[-1].end()))
                self.assertEqual([m.group().upper() for m in parts[:3]], node.keywords)
                cursor = 3
                for field in node.arguments:
                    self.assertIsInstance(field, ast.GeometryOption)
                    end = cursor + len(field.kind.split())
                    text = " ".join(m.group().upper() for m in parts[cursor:end])
                    self.assertEqual(field.kind, text)
                    self.assertEqual(field.start_offset, parts[cursor].start())
                    if field.kind in {"NAME", "!NAME"}:
                        self.assertEqual(len(field.arguments), 2)
                        for item, token in zip(field.arguments, parts[end:], strict=True):
                            self.assertEqual((item.start_offset, item.end_offset), token.span())
                            self.assertEqual(item.source_text, token.group())
                            if index in (2, 3):
                                self.assertIsInstance(item, ast.StringLiteral)
                                self.assertEqual(item.value, token.group()[1:-1])
                            else:
                                self.assertIsInstance(item, ast.TraceName)
                                self.assertEqual(item.name, token.group())
                        end = len(parts)
                    else:
                        self.assertEqual(field.arguments, [])
                    self.assertEqual(field.end_offset, parts[end-1].end())
                    cursor = end
                self.assertEqual(cursor, len(parts))
                self.assertEqual(node.arguments[0].kind, "YES")
                if index != 1:
                    self.assertEqual(node.arguments[-2].kind, "||" if index == 2 else "&&")
                    self.assertEqual(node.arguments[-1].kind, "!NAME" if index == 6 else "NAME")
