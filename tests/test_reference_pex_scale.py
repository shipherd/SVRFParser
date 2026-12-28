"""Verify complete PEX scaling examples from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TOPICS = {"PEX SCALE COUPLING", "PEX SCALE RESISTANCE", "PEX MAGNIFY"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexScaleTests(CrossParserChecks):
    def check_number(self, field, token):
        self.assertIsInstance(field, ast.NumberLiteral)
        self.assertEqual((field.start_offset, field.end_offset), token.span())
        self.assertEqual(field.value, float(token[0]))

    def test_marked_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_TOPICS))
        self.assertEqual(set(pages), _TOPICS)
        for title, blocks in pages.items():
            for index in (1, 2):
                with self.subTest(topic=title, block=index):
                    src = blocks[index-1]
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    tokens = list(re.finditer(r"\S+", src))
                    self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                    fields = tokens[len(title.split()):]
                    if title == "PEX MAGNIFY":
                        if index == 1:
                            value, = node.arguments
                            self.check_number(value, fields[0])
                        else:
                            for axis, key, value in zip(node.arguments, fields[::2], fields[1::2], strict=True):
                                self.assertIsInstance(axis, ast.GeometryOption)
                                self.assertEqual(axis.kind, key[0].upper())
                                self.assertEqual((axis.start_offset, axis.end_offset), (key.start(), value.end()))
                                self.check_number(axis.arguments[0], value)
                        self.check(src)
                    else:
                        *layers, factor = node.arguments
                        self.assertEqual(len(layers), 2 if title.endswith("COUPLING") else 1)
                        self.check_number(factor, fields[-1])
                        for layer, name in zip(layers, fields[:-1], strict=True):
                            self.assertIsInstance(layer, ast.LayerRef)
                            self.assertEqual((layer.start_offset, layer.end_offset), name.span())
                            self.assertEqual(layer.name, name[0].upper())
                        # These listings do not declare their layer inputs.
                        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *t.span())
                                                     for t in fields[:-1]])
