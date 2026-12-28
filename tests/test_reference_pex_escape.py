"""Check original netlist character-list operands without embedding example text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


ESCAPE = "PEX NETLIST ESCAPE CHARACTERS"
MAP = "PEX NETLIST CHARACTER MAP"
SHAPES = {
    ESCAPE: (("literal",), ("OFF",)),
    MAP: (("literal",), ("literal",), ("NONE",), ("REMOVE",), ("literal", "REMOVE")),
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexEscape(CrossParserChecks):
    def check_literal(self, value, token):
        self.assertIsInstance(value, ast.StringLiteral)
        self.assertTrue(token[0].startswith('"') and token[0].endswith('"'))
        self.assertTrue(value.value == token[0][1:-1], "Character-list spelling changed")
        self.assertTrue(value.source_text == token[0], "Quoted operand changed")
        self.assertEqual((value.start_offset, value.end_offset), token.span())

    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=SHAPES))
        self.assertEqual({k: len(v) for k, v in pages.items()}, {ESCAPE: 2, MAP: 5})
        for title, shapes in SHAPES.items():
            for index, (src, shape) in enumerate(zip(pages[title], shapes, strict=True), 1):
                with self.subTest(topic=title, block=index):
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    self.assertTrue(src[:len(title)].upper() == title)
                    tokens = re.compile(r'"[^"]*"|\S+').finditer(src, len(title))
                    for arg, kind in zip(node.arguments, shape, strict=True):
                        first = next(tokens)
                        if kind == "literal":
                            self.check_literal(arg, first)
                            if title == ESCAPE:
                                self.assertEqual(arg.value.count("\\"), 1)
                            continue
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual(arg.kind, kind)
                        self.assertTrue(first[0].upper() == kind)
                        last = first
                        if kind == "REMOVE":
                            value, = arg.arguments
                            last = next(tokens)
                            self.check_literal(value, last)
                        else:
                            self.assertEqual(arg.arguments, [])
                        self.assertEqual((arg.start_offset, arg.end_offset), (first.start(), last.end()))
                    self.assertIsNone(next(tokens, None))
