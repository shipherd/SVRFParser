"""Check complete inductance settings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


FILTER = "PEX INDUCTANCE FILTER"
DRIVER = "PEX INDUCTANCE DRIVER FILE"
EXTRACT = "PEX INDUCTANCE EXTRACT LAYERS"
DECKS = {FILTER: (1, 2, 3, 4), DRIVER: (1,), EXTRACT: (1,)}
VALIDATE = {FILTER: DECKS[FILTER], DRIVER: DECKS[DRIVER]}
_FIELD = re.compile(r'"([^"]*)"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductanceSettings(CrossParserChecks):
    def test_complete_rule_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=set(DECKS)))
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(range(1, len(blocks)+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    words = list(_FIELD.finditer(src))
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    fields = words[len(node.keywords):]
                    args = node.arguments
                    if title == FILTER:
                        mode, *options = args
                        self.assertIsInstance(mode, ast.GeometryOption)
                        self.assertEqual((mode.kind, mode.arguments), (fields[0][0].upper(), []))
                        self.assertEqual((mode.start_offset, mode.end_offset), fields[0].span())
                        self.assertEqual(len(options), int(len(fields) > 1))
                        if options:
                            tags, = options
                            self.assertIsInstance(tags, ast.GeometryOption)
                            self.assertEqual((mode.kind, tags.kind), ("FILE", "TAG"))
                            self.assertEqual((tags.start_offset, tags.end_offset), (fields[1].start(), fields[-1].end()))
                            self.check_names(tags.arguments, fields[2:], False)
                    else:
                        self.check_names(args, fields, title == EXTRACT)
                    if index in VALIDATE.get(title, ()):
                        self.check(src)

    def check_names(self, args, fields, layer):
        for arg, word in zip(args, fields, strict=True):
            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
            if word[1] is not None:
                self.assertIsInstance(arg, ast.StringLiteral)
                self.assertTrue(arg.value == word[1])
            else:
                self.assertIsInstance(arg, ast.LayerRef if layer else ast.TraceName)
                self.assertTrue(arg.name == (word[0].upper() if layer else word[0]))
