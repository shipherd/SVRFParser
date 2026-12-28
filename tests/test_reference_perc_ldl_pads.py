"""Optional local checks for PERC LDL probe and pad layer listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DISTRIBUTE = "PERC LDL DISTRIBUTE PROBE"
PEX = "PERC LDL PEX PAD LAYER"
PAIR = "PERC LDL PROBE PAD LAYERS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePercLdlPads(CrossParserChecks):
    def assert_listing(self, command, src, count):
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, command.split())
        words = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
        self.assertEqual(len(words), len(command.split()) + count)
        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
        contexts = annotate_expression_contexts(tree)
        operands = words[-count:]
        for field, word in zip(node.arguments, operands, strict=True):
            self.assertIsInstance(field, ast.LayerRef)
            self.assertEqual((field.start_offset, field.end_offset), word.span())
            self.assertTrue(field.name == word[0].upper() and field.source_text == word[0])
            self.assertEqual(contexts.semantic_context_for(field), "layer")
        if command == PAIR:
            self.check(src)
        else:
            self.check_diagnostics(src, [("semantic.reference.undefined", "error", *operands[0].span())])
            self.check(src + "\nLAYER " + operands[0][0] + " 41")

    def test_worked_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        counts = {DISTRIBUTE: 1, PEX: 1, PAIR: 2}
        pages = dict(reference_pages(root, titles=counts))
        for command, count in counts.items():
            with self.subTest(command=command):
                src, = pages[command]
                self.assert_listing(command, src, count)

    def test_mapping_in_description(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={PAIR}, all_pre=True))
        self.assert_listing(PAIR, pages[PAIR][0], 2)
