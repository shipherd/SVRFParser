"""Independent field and span checks for the complete local input-flag listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {
    "FLAG ACUTE": (1, 2), "FLAG ANGLED": (1,), "FLAG NONSIMPLE": (1,),
    "FLAG NONSIMPLE PATH": (1,), "FLAG OFFGRID": (1,), "FLAG SKEW": (1, 2),
}
VALIDATE = DECKS
_ROW = re.compile(
    r"(?:\s*//[^\r\n]*[\r\n]+)*\s*"
    r"(?P<row>(?P<head>FLAG\s+\w+(?:\s+PATH)?)\s+(?P<mode>YES|NO)(?:\s+(?P<list>LIST\s+ALL))?)\s*",
    re.IGNORECASE | re.ASCII,
)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceInputFlags(CrossParserChecks):
    def assert_site(self, node, source, span):
        start, end = span
        self.assertEqual((node.start_offset, node.end_offset), span)
        self.assertEqual((node.line, node.col), (source.count("\n", 0, start)+1, start-source.rfind("\n", 0, start)))
        self.assertEqual((node.end_line, node.end_col), (source.count("\n", 0, end)+1, end-source.rfind("\n", 0, end)))
        self.assertTrue(node.source_text == source[start:end])

    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            self.assertEqual(len(pages[title]), len(indices))
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    match = _ROW.fullmatch(src)
                    self.assertIsNotNone(match)
                    self.assertEqual(match["head"].upper().split(), title.split())
                    self.assertEqual(match["mode"].upper(), "NO" if index == 1 else "YES")
                    self.assertEqual(bool(match["list"]), index == 2)
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assert_site(node, src, match.span("row"))
                    if title.endswith(" PATH"):
                        self.assertEqual(node.keywords, [*title.split(), match["mode"].upper()])
                        self.assertEqual(node.arguments, [])
                        continue
                    self.assertEqual(node.keywords, title.split())
                    for arg, name in zip(node.arguments, ("mode", "list")[:index], strict=True):
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), (" ".join(match[name].upper().split()), []))
                        self.assert_site(arg, src, match.span(name))
