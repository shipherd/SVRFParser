"""Optional local checks for PERC LDL reduction examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CELLS = "PERC LDL LAYOUT REDUCE CELL LIST"
TOP = "PERC LDL LAYOUT REDUCE TOP LAYERS"
BELOW = "PERC LDL LAYOUT REDUCE BELOW PROBE LAYERS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePercLdlReduce(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={CELLS, TOP, BELOW}))

    def assert_selectors(self, src, node, command, count):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, command.split())
        start = src.upper().index(command)
        words = list(re.compile(r"\S+").finditer(src, start))
        self.assertEqual(len(words), len(command.split()) + count)
        self.assertEqual((node.start_offset, node.end_offset), (start, words[-1].end()))
        for arg, word in zip(node.arguments, words[-count:], strict=True):
            self.assertIsInstance(arg, ast.LayerRef)
            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
            self.assertEqual(arg.source_text, word.group())
            self.assertEqual(arg.name, word.group() if command == CELLS else word.group().upper())
        return words[-count:]

    def test_layout_cell_list(self):
        src, = self.pages[CELLS]
        tree, _ = self.trees(src)
        self.check(src)
        declaration, use = tree.statements
        self.assertEqual(declaration.keywords, ["LAYOUT", "CELL", "LIST"])
        self.assert_selectors(src, use, CELLS, 1)
        self.assertEqual(use.arguments[0].name, declaration.arguments[0].name)

    def test_below_probe_layers(self):
        src, = self.pages[BELOW]
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.arguments), (BELOW.split(), []))
        self.assertEqual(node.source_text, src.strip())

    def test_top_layers_statement_only(self):
        block, = self.pages[TOP]
        # The hash-prefixed caption is not an SVRF comment or preprocessor directive.
        caption, src = block.splitlines()
        self.assertTrue(caption.startswith("# "))
        tree, _ = self.trees(src)
        node, = tree.statements
        words = self.assert_selectors(src, node, TOP, 5)
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *w.span()) for w in words])

        declarations = [f"LAYER {w.group()} {i}" for i, w in enumerate(words, 1)]
        deck = "\n".join([*declarations, src, TOP + " 6", BELOW])
        tree, _ = self.trees(deck)
        self.check(deck)
        first, second, below = tree.statements[len(declarations):]
        self.assertTrue(first.structurally_equal(node))
        self.assertEqual(second.keywords, TOP.split())
        self.assertIsInstance(second.arguments[0], ast.NumberLiteral)
        self.assertEqual(below.keywords, BELOW.split())
