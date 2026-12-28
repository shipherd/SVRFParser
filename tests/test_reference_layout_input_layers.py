"""Whole layout input layer listings, supplied only by the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, layout_input_layers
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


MERGE = "LAYOUT MERGE ON INPUT"
TOP = "LAYOUT TOP LAYER"
DECKS = {MERGE: (1,), TOP: (1,)}
VALIDATE = {MERGE: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLayoutInputLayersTests(CrossParserChecks):
    def assert_site(self, node, src, start, end):
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for pos, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1+src.count("\n", 0, pos), pos-src.rfind("\n", 0, pos)))

    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            self.assertEqual(tuple(range(1, len(pages[title])+1)), indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    rows = []
                    for line in re.finditer(r"[^\r\n]+", src):
                        end = line.start() + len(line[0].partition("//")[0])
                        words = list(re.compile(r"\S+").finditer(src, line.start(), end))
                        if words:
                            rows.append(words)
                    head = title.split()
                    self.assertEqual([len(row)-len(head) for row in rows], [1] if title == MERGE else [11, 2])
                    tree, _ = self.trees(src)
                    layers = []
                    for node, words in zip(tree.statements, rows, strict=True):
                        self.assertTrue([w[0].upper() for w in words[:len(head)]] == head)
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, head)
                        self.assertIsNone(node.property_block)
                        self.assert_site(node, src, words[0].start(), words[-1].end())
                        fields = layout_input_layers.fields(node)
                        for (role, arg), token in zip(fields, words[len(head):], strict=True):
                            self.assert_site(arg, src, *token.span())
                            if title == MERGE:
                                self.assertEqual(role, "literal")
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertIn(token[0].upper(), {"YES", "NO"})
                                self.assertEqual((arg.kind, arg.arguments), (token[0].upper(), []))
                            else:
                                self.assertEqual(role, "layer")
                                self.assertIsInstance(arg, ast.LayerRef)
                                self.assertTrue(arg.name == token[0].upper())
                                layers.append(token)
                    self.assertEqual(not layers, index in VALIDATE.get(title, ()))
                    for strict, severity in ((True, "error"), (False, "warning")):
                        want = [("semantic.reference.undefined", severity, *w.span()) for w in layers]
                        self.check_diagnostics(src, want, strict=strict)
                    if layers:
                        names = dict.fromkeys(w[0].upper() for w in layers)
                        declarations = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
                        self.check(declarations + src)
