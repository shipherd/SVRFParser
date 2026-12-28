"""Check the original layout-edit examples at runtime, including the disabled order switch."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import LAYOUT_EDIT_EXAMPLES, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLayoutEdits(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=set(LAYOUT_EDIT_EXAMPLES)))

    def test_text_commands_and_order_switch(self):
        for title in ("LAYOUT RENAME TEXT", "LAYOUT RENAME TEXT ORDER"):
            for index in LAYOUT_EDIT_EXAMPLES[title]:
                src = self.pages[title][index-1]
                tree, _ = self.trees(src)
                self.check(src)
                rows = [n for n in tree.statements if isinstance(n, ast.Directive)
                        and n.keywords == ["LAYOUT", "RENAME", "TEXT"]]
                heads = list(re.finditer(r"(?im)^[ \t]*(LAYOUT\s+RENAME\s+TEXT)\b", src))
                self.assertEqual([n.start_offset for n in rows], [m.start(1) for m in heads])
                edits = [n for n in tree.walk() if isinstance(n, ast.LayoutTextEdit)]
                quotes = list(re.finditer(r'"((?:\\.|[^"\\])*)"', src))
                # The example's commands are quoted; names may be quoted too.
                commands = [m for m in quotes if m[1] and m[1].count(m[1][0]) == 3 and m[1][0] in "/_"]
                self.assertEqual(len(edits), len(commands))
                for match, edit in zip(commands, edits, strict=True):
                    self.assertEqual((edit.start_offset, edit.end_offset), match.span())
                    decoded = re.sub(r"\\(.)", r"\1", match[1])
                    self.assertEqual(edit.delimiter.join(("", edit.search, edit.replacement, edit.flags)), decoded)
                if title.endswith("ORDER"):
                    enabled = re.sub(r"(?im)^//\s*(?=LAYOUT RENAME TEXT ORDER)", "", src)
                    self.assertNotEqual(enabled, src)
                    changed, _ = self.trees(enabled)
                    self.assertEqual(changed.statements[0].keywords, title.split())
                    self.assertEqual(changed.statements[0].arguments, ["DICTIONARY"])
                    self.assertEqual(len(edits), 4)
                    self.check(enabled)

    def test_ignores_cell_renames_and_input_file(self):
        counts = {}
        for title in ("LAYOUT IGNORE TEXT", "LAYOUT IGNORE LAYER", "LAYOUT RENAME CELL", "LAYOUT RENAME ALL"):
            counts[title] = 0
            for index in LAYOUT_EDIT_EXAMPLES[title]:
                src = self.pages[title][index-1]
                tree, _ = self.trees(src)
                self.check(src)
                hits = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == title.split()]
                heads = list(re.finditer(r"(?im)^[ \t]*("+title+r")\b", src))
                self.assertEqual([h.start(1) for h in heads], [n.start_offset for n in hits])
                for node in hits:
                    counts[title] += 1
                    args = node.arguments
                    if title.endswith("TEXT"):
                        self.assertEqual(args[0].kind, "CELL LIST")
                        site, = args[0].arguments
                        name = re.search(r'(?i)CELL\s+LIST\s+"?(\w+)', node.source_text)[1]
                        self.assertEqual(site.source_text.strip('"'), name)
                        self.assertEqual("BY LAYER" in node.source_text.upper(), any(a.kind == "BY LAYER" for a in args))
                    elif title.endswith("ALL"):
                        self.assertEqual(args, ["YES"])
                    else:
                        self.assertEqual([a.value for a in args], [w.strip('"') for w in node.source_text.split()[3:]])
        self.assertEqual(list(counts.values()), [6, 1, 3, 1])
