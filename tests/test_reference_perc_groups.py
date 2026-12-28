"""Check complete PERC decks and operand tables in the optional reference."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages
from tests.test_reference_numeric import Tables


GROUP = "PERC GROUP"
REPORT = "PERC REPORT OPTION"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePercGroups(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={GROUP, REPORT}))
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        cls.tables = {}
        for topic in dictionary_leaves(toc):
            title = " ".join(topic["title"].upper().split())
            if title in cls.pages:
                table = Tables()
                table.feed((root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8"))
                cls.tables[title] = table.rows

    def test_complete_listings(self):
        for title, expected in ((GROUP, (3,)), (REPORT, (1,))):
            with self.subTest(title=title):
                blocks = self.pages[title]
                row = re.compile(r"(?im)^[ \t]*(" + title + r")[ \t]+([^/\r\n]+)")
                # Skip incomplete commands and output that mentions a load.
                indices = tuple(i for i, src in enumerate(blocks, 1) if "..." not in src and row.search(src))
                self.assertEqual(indices, expected)
                for i in indices:
                    src = blocks[i-1]
                    self.check(src)
                    tree, _ = self.trees(src)
                    self.assertTrue(any(isinstance(n, ast.PercLoad) for n in tree.statements))
                    node, = (n for n in tree.statements if isinstance(n, ast.Directive)
                             and n.keywords == title.split())
                    match, = row.finditer(src)
                    fields = list(re.compile(r"\S+").finditer(src, *match.span(2)))
                    self.assertEqual((node.start_offset, node.end_offset), (match.start(1), fields[-1].end()))
                    for field, word in zip(node.arguments, fields, strict=True):
                        self.assertEqual((field.start_offset, field.end_offset), word.span())
                        if title == GROUP:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, word[0])
                        else:
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (word[0].upper(), []))

    def test_group_keyword_table(self):
        names = [name for row in self.tables[GROUP] for name in row if name]
        self.assertEqual(len(set(names)), 11)
        for i, name in enumerate(names):
            with self.subTest(index=i):
                src = f"{GROUP} {name} Probe"
                self.trees(src)
                self.check(src, "semantic.directive.invalid_value", name)

    def test_option_table(self):
        flags = [name for name, _ in self.tables[REPORT][1:]]
        self.assertEqual(len(set(flags)), 13)
        for i, name in enumerate(flags):
            with self.subTest(index=i):
                src = REPORT + "\n" + name.lower()
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, REPORT.split())
                arg, = node.arguments
                self.assertIsInstance(arg, ast.GeometryOption)
                self.assertEqual((arg.kind, arg.arguments), (name, []))
                self.assertEqual((arg.start_offset, arg.end_offset), (len(REPORT)+1, len(src)))
