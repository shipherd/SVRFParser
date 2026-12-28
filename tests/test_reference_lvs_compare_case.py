"""Located comparison settings in the optional reference examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "LVS COMPARE CASE"
STRICT = HEAD + " STRICT"
DECKS = {HEAD: (1, 2, 3), STRICT: (1, 2)}
VALIDATE = {HEAD: DECKS[HEAD], STRICT: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsCompareCase(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        for title, indices in DECKS.items():
            for index in indices:
                with self.subTest(topic=title, block=index):
                    src = pages[title][index - 1]
                    tree, _ = self.trees(src)
                    code = re.sub(r"//[^\r\n]*", lambda m: " " * len(m[0]), src)
                    rows = [list(re.compile(r"\S+").finditer(code, *line.span()))
                            for line in re.finditer(r"[^\r\n]+", code) if line[0].strip()]
                    if index in VALIDATE[title]:
                        self.check(src)
                    else:
                        self.assertEqual((title, index), (STRICT, 2))
                        comparison, enforcement, *_ = rows
                        self.assertEqual([w[0].upper() for w in comparison], [*HEAD.split(), "YES"])
                        self.assertEqual([w[0].upper() for w in enforcement], [*STRICT.split(), "YES"])
                        error = ("semantic.lvs_compare_case.strict", "error",
                                 comparison[0].start(), comparison[-1].end())
                        self.check_diagnostics(src, [error])
                        self.check_diagnostics(src, [error], strict=False)
                    selected = []
                    for node, row in zip(tree.statements, rows, strict=True):
                        self.assertIsInstance(node, ast.Directive)
                        words = [word[0].upper() for word in row]
                        self.assertTrue(node.keywords + node.arguments == words)
                        self.assertIsNone(node.property_block)
                        self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), row[-1].end()))
                        if words[:3] == HEAD.split() and words[3] != "STRICT":
                            self.assertEqual(node.keywords, HEAD.split())
                            value, = node.arguments
                            self.assertIs(type(value), str)
                            self.assertTrue(value == words[3])
                            selected.append(value)
                            site = node.argument_site(0)
                            self.assertEqual((site.start_offset, site.end_offset), row[3].span())
                            self.assertTrue(site.source_text == row[3][0])
                        else:
                            self.assertEqual(node.arguments, [])
                            self.assertIn(" ".join(words[:-1]), {"SOURCE CASE", "LAYOUT CASE", STRICT})
                            self.assertIn(words[-1], {"YES", "NO"})
                    expected = ("NO", "NAMES", "YES")[index - 1] if title == HEAD else "YES"
                    self.assertEqual(selected, [expected])
