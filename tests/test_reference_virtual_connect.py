"""Grade the complete external virtual connection examples against their source rows."""
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import VIRTUAL_EXAMPLES, reference_pages

_ROW = re.compile(r"(?im)^[ \t]*(VIRTUAL[ \t]+CONNECT|LVS[ \t]+CELL[ \t]+LIST)\b[^\r\n]*")
_FIELD = re.compile(r'"[^"]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceVirtualConnect(CrossParserChecks):
    def test_marked_blocks(self):
        totals = [0, 0]
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=VIRTUAL_EXAMPLES))
        for title, indices in VIRTUAL_EXAMPLES.items():
            for index in indices:
                with self.subTest(title=title, block=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    rows = list(_ROW.finditer(src))
                    nodes = [n for n in tree.statements if isinstance(n, ast.Directive)
                             and (n.keywords[:2] == ["VIRTUAL", "CONNECT"] or n.keywords[:3] == ["LVS", "CELL", "LIST"])]
                    self.assertTrue(rows)
                    self.assertEqual(len(rows), len(nodes))
                    errors = []
                    for m, n in zip(rows, nodes, strict=True):
                        start = m.start(1)
                        words = list(_FIELD.finditer(src, start, m.end() if "//" not in m[0] else src.index("//", start)))
                        self.assertEqual((n.start_offset, n.end_offset), (start, words[-1].end()))
                        count = len(n.keywords)
                        self.assertEqual(n.keywords, [w[0].upper() for w in words[:count]])
                        tail = iter(words[count:])
                        for f in n.arguments:
                            word = next(tail)
                            if isinstance(f, ast.GeometryOption):
                                keys = f.kind.split()
                                self.assertEqual(word[0].upper(), keys[0])
                                last = word
                                for k in keys[1:]:
                                    last = next(tail)
                                    self.assertEqual(last[0].upper(), k)
                                for entry in f.arguments:
                                    last = next(tail)
                                    self.check_name(entry, last)
                                self.assertEqual((f.start_offset, f.end_offset), (word.start(), last.end()))
                                if f.kind == "PORTS ONLY":
                                    errors.append(("semantic.virtual_connect.ports_only", "error", word.start(), last.end()))
                            elif isinstance(f, ast.NumberLiteral):
                                self.assertEqual((f.value, f.start_offset, f.end_offset), (int(word[0]), word.start(), word.end()))
                            elif isinstance(f, str):
                                self.assertEqual(n.keywords[:3], ["VIRTUAL", "CONNECT", "SEMICOLON"])
                                self.assertEqual(f, word[0].upper())
                            else:
                                self.check_name(f, word)
                        self.assertIsNone(next(tail, None))
                    negative = title == "VIRTUAL CONNECT NAME" and index == 8
                    self.assertEqual(len(errors), 2 if negative else 0)
                    self.check_diagnostics(src, errors)
                    totals[negative] += 1
        self.assertEqual(totals, [22, 1])

    def check_name(self, field, word):
        raw = word[0]
        self.assertIsInstance(field, ast.StringLiteral if raw.startswith('"') else ast.TraceName)
        self.assertEqual((field.value if raw.startswith('"') else field.name, field.start_offset, field.end_offset),
                         (raw.strip('"'), word.start(), word.end()))

    def test_duplicate_cell_in_prose(self):
        pages = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={"LVS CELL LIST"}, all_pre=True)
        count = 0
        for _, blocks in pages:
            for src in blocks:
                rows = [r.split() for r in src.splitlines() if r.strip()]
                if len(rows) != 2 or any(r[:3] != ["LVS", "CELL", "LIST"] for r in rows):
                    continue
                duplicates = set(rows[0][4:]) & set(rows[1][4:])
                if not duplicates:
                    continue
                self.assertEqual(len(duplicates), 1)
                self.assertNotEqual(rows[0][3], rows[1][3])
                self.trees(src)
                self.check(src, "semantic.virtual_connect.duplicate_cell", duplicates.pop())
                count += 1
        self.assertEqual(count, 1)
