"""Check complete fault report inputs against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


SHORTS = "PEX REPORT SHORTS"
OPENS = "PEX REPORT OPENS"
DECKS = {SHORTS: (1, 3), OPENS: (1, 3, 5)}
VALIDATE = DECKS
_FLAGS = {SHORTS: (None, "MINSPACING"), OPENS: (None, "WEAKCONNECTIONS", "CREATESHORTS")}
_ROW = re.compile(
    r"\s*(?P<row>PEX\s+REPORT\s+(?P<kind>SHORTS|OPENS)\s+(?P<path>\S+)"
    r"(?:\s+(?P<option>(?P<flag>MINSPACING|WEAKCONNECTIONS|CREATESHORTS)\s+(?P<mode>YES|NO)))?)\s*", re.I)


def _position(src, offset):
    return src.count("\n", 0, offset) + 1, offset - src.rfind("\n", 0, offset)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexFaultReports(CrossParserChecks):
    def site(self, node, kind, match, group):
        start, end = match.span(group)
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual((node.line, node.col), _position(match.string, start))
        self.assertEqual((node.end_line, node.end_col), _position(match.string, end))
        self.assertTrue(node.source_text == match[group])

    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        for head, indices in DECKS.items():
            blocks = pages[head]
            marked = tuple(i for i, src in enumerate(blocks, 1) if re.search(r"(?im)^\s*PEX\s+REPORT\b", src))
            self.assertEqual(marked, indices)
            for index, flag in zip(indices, _FLAGS[head], strict=True):
                with self.subTest(head=head, index=index):
                    src = blocks[index - 1]
                    match = _ROW.fullmatch(src)
                    self.assertIsNotNone(match)
                    self.assertEqual(match["kind"].upper(), head.split()[-1])
                    self.assertEqual(match["flag"] and match["flag"].upper(), flag)
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    node, = tree.statements
                    self.site(node, ast.Directive, match, "row")
                    self.assertEqual(node.keywords, head.split())
                    name, *options = node.arguments
                    self.site(name, ast.TraceName, match, "path")
                    self.assertTrue(name.name == match["path"])
                    self.assertEqual(len(options), int(flag is not None))
                    if flag:
                        option, = options
                        self.site(option, ast.GeometryOption, match, "option")
                        self.assertEqual(option.kind, flag)
                        mode, = option.arguments
                        self.site(mode, ast.GeometryOption, match, "mode")
                        self.assertEqual((mode.kind, mode.arguments), (match["mode"].upper(), []))
