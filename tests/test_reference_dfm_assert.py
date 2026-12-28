"""Complete SVRF assertions from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmAssert(CrossParserChecks):
    def test_macro_call_fragments(self):
        # These are fragments, not whole examples. Preserve all operand positions.
        title = "DFM ASSERT"
        blocks = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={title}))[title]
        for index, argument, codes in (
            (2, 1, ("semantic.reference.undefined",)),
            (4, 0, ("semantic.dfm_assert.nodal",)),
            (5, 0, ("semantic.dfm_assert.layer", "semantic.dfm_assert.nodal")),
        ):
            with self.subTest(block=index):
                src, count = re.subn(r"(?m)^([ \t]*)\.\.\.(?=[ \t]*\r?$)", r"\1   ", blocks[index-1])
                self.assertEqual(count, 1)
                call = list(re.finditer(r"(?im)^\s*CMACRO\s+\w+\s+(\w+)\s+(\w+)", src))[-1]
                tree, _ = self.trees(src)
                actual = tree.statements[-1].arguments[argument]
                span = call.span(argument + 1)
                self.assertEqual((actual.start_offset, actual.end_offset), span)
                self.check_diagnostics(src, [(code, "error", *span) for code in codes])

    def test_layer_assertions(self):
        title = "DFM ASSERT"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 9)
        # Other blocks are incomplete macro bodies or TVF, not complete SVRF.
        for index, count in ((1, 0), (3, 2)):
            with self.subTest(block=index):
                src = blocks[index-1]
                tokens = list(re.finditer(r"\w+|\[|\]", src))
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (tokens[0].start(), tokens[-1].end()))
                clause, = node.arguments
                self.assertIsInstance(clause, ast.GeometryOption)
                self.assertEqual(clause.kind, "LAYERS")
                self.assertEqual((clause.start_offset, clause.end_offset), (tokens[2].start(), tokens[-1].end()))
                layers = clause.arguments
                if count:
                    group, *layers = layers
                    self.assertIsInstance(group, ast.BracketExpr)
                    self.assertEqual((group.start_offset, group.end_offset), (tokens[3].start(), tokens[-3].end()))
                    self.assertEqual(len(group.items), count)
                    self.assertEqual({f.kind for f in group.items}, {"POLYGON", "NODAL"})
                    for field, token in zip(group.items, tokens[4:-3], strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.source_text), (token.group().upper(), token.group()))
                        self.assertEqual((field.start_offset, field.end_offset), token.span())
                self.assertEqual(len(layers), 2)
                for layer, token in zip(layers, tokens[-2:], strict=True):
                    self.assertIsInstance(layer, ast.LayerRef)
                    self.assertEqual((layer.name, layer.source_text), (token.group().upper(), token.group()))
                    self.assertEqual((layer.start_offset, layer.end_offset), token.span())
                self.check_diagnostics(src, [("semantic.reference.undefined", "error", *t.span()) for t in tokens[-2:]])
