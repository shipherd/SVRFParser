"""Check original fieldsolver listings when the external manual is configured."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


BOUNDARY = "PEX FIELDSOLVER BOUNDARY"
SPACING = "PEX FIELDSOLVER ENDCAP SPACING"
ENVIRONMENT = "PEX FIELDSOLVER ENVIRONMENT"
_BLOCKS = {BOUNDARY: 3, SPACING: 1, ENVIRONMENT: 1}
_ROW = re.compile(r"(?im)^[ \t]*(PEX\b[^\r\n]*\S)[ \t]*\r?$")
_FIELD = re.compile(r'"[^"]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceFieldsolverTests(CrossParserChecks):
    def check_field(self, field, token, kind):
        self.assertIsInstance(field, kind)
        self.assertEqual((field.start_offset, field.end_offset), token.span())
        if kind is ast.GeometryOption:
            self.assertEqual((field.kind, field.arguments), (token[0].upper(), []))
        elif kind is ast.StringLiteral:
            self.assertTrue(field.value == token[0][1:-1], "Environment setting changed")
        else:
            self.assertEqual(field.value, float(token[0]))

    def check_boundary(self, args, tokens):
        for flag, word in zip(args[:2], tokens[:2], strict=True):
            self.check_field(flag, word, ast.GeometryOption)
        self.assertIn(args[0].kind, {"X", "Y"})
        self.assertIn(args[1].kind, {"REFLECTIVE", "PERIODIC"})
        if len(tokens) == 2:
            self.assertEqual(len(args), 2)
            return
        key, low, high = tokens[2:]
        option, = args[2:]
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertIn(option.kind, {"BY_EXTENT", "BY_ENCLOSURE"})
        self.assertEqual(option.kind, key[0].upper())
        self.assertEqual((option.start_offset, option.end_offset), (key.start(), high.end()))
        for value, token in zip(option.arguments, (low, high), strict=True):
            self.check_field(value, token, ast.NumberLiteral)

    def test_worked_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=_BLOCKS))
        self.assertEqual({title: len(blocks) for title, blocks in pages.items()}, _BLOCKS)
        for title, blocks in pages.items():
            for index, src in enumerate(blocks, 1):
                with self.subTest(title=title, block=index):
                    self.check(src)
                    tree, _ = self.trees(src)
                    self.assertEqual(len(tree.statements), 2 if title == BOUNDARY else 1)
                    for node, row in zip(tree.statements, _ROW.finditer(src), strict=True):
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, title.split())
                        self.assertEqual((node.start_offset, node.end_offset), row.span(1))
                        tokens = list(_FIELD.finditer(src, *row.span(1)))[len(node.keywords):]
                        if title == BOUNDARY:
                            self.check_boundary(node.arguments, tokens)
                        elif title == SPACING:
                            value, = node.arguments
                            token, = tokens
                            self.check_field(value, token, ast.NumberLiteral)
                        else:
                            self.assertEqual(len(node.arguments), 2)
                            for setting, token in zip(node.arguments, tokens, strict=True):
                                self.check_field(setting, token, ast.StringLiteral)
