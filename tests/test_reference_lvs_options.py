"""Check LVS naming examples and report options from the optional local manual."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.printer import SvrfPrinter
from svrf_parser.svrf_spec.dictionary_source import _Usage, dictionary_leaves
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import chapter_blocks, reference_pages
from tests.test_reference_edge_length import Words
from tests.test_reference_numeric import Tables


_NAMES = "LVS NON USER NAME"
_REPORT = "LVS REPORT OPTION"
_ROW = re.compile(r'(?im)^[ \t]*(LVS NON USER NAME)[ \t]+(INSTANCE|NET|PORT)'
                  r'((?:[ \t]+"[^"\r\n]*")+)[ \t]*\r?$')
_PATTERN = re.compile(r'"([^"\r\n]*)"')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsOptions(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={_NAMES, _REPORT}))
        toc = json.loads((cls.root / "toc.json").read_text(encoding="utf-8-sig"))
        topic, = (p for p in dictionary_leaves(toc) if p["title"].upper() == _REPORT)
        cls.report = (cls.root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8")

    def check_listing(self, src):
        self.check(src)
        tree, _ = self.trees(src)
        # trees() already reparses native output in Python. Check the reverse too.
        if os.getenv("SVRF_NATIVE_EXE"):
            formatted = SvrfPrinter().emit(tree)
            native = json.loads(self.native(formatted, "--strict", "--ast"))
            self.assertTrue(native == tree.to_dict(False), "Native reparse changed Python output")
        return tree.statements

    def check_option(self, field, word, span):
        self.assertIsInstance(field, ast.GeometryOption)
        self.assertEqual((field.kind, field.arguments), (word.upper(), []))
        self.assertEqual((field.start_offset, field.end_offset), span)

    def test_non_user_name_listings(self):
        blocks = self.pages[_NAMES]
        self.assertEqual(len(blocks), 6)
        counts = []
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                rows = list(_ROW.finditer(src))
                self.assertFalse(_ROW.sub("", src).strip())
                counts.append([len(_PATTERN.findall(row[3])) for row in rows])
                statements = self.check_listing(src)
                self.assertEqual(len(statements), len(rows))
                for node, row in zip(statements, rows, strict=True):
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.start_offset, node.end_offset), (row.start(1), row.end(3)))
                    self.assertEqual(node.keywords, _NAMES.split())
                    selector, *patterns = node.arguments
                    self.check_option(selector, row[2], row.span(2))
                    matches = _PATTERN.finditer(src, *row.span(3))
                    for field, match in zip(patterns, matches, strict=True):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertTrue(field.value == match[1], "Changed regular expression")
                        self.assertEqual((field.start_offset, field.end_offset), match.span())
        self.assertEqual(counts, [[1], [1], [2], [1], [1, 1], [1]])

    def test_report_examples_are_output(self):
        # Each example compares two report excerpts, not two input decks.
        marked = self.pages[_REPORT]
        all_blocks = chapter_blocks(self.root, "LVS Report Option")
        self.assertEqual((len(marked), len(all_blocks)), (10, 14))
        self.assertTrue(all_blocks[4:] == marked)
        self.assertFalse(any(re.search(r"(?i)\bLVS\s+REPORT\s+OPTION\b", b) for b in all_blocks))

    def test_report_options_from_prose_and_table(self):
        # Construct inputs from the captions and option column, never the logs.
        prose = Words()
        prose.feed(self.report)
        examples = " ".join(" ".join(prose.text).split()).rsplit("Examples", 1)[-1]
        captions = re.findall(r"(?i:\boutput\b[^.]*?\bLVS Report Option)\s+([A-Z0-9]+)\b", examples)
        self.assertEqual(len(set(captions)), 5)
        self.assertEqual(2 * len(captions), len(self.pages[_REPORT]))

        table = Tables()
        table.feed(self.report)
        flags = [flag for flag, _ in table.rows[1:]]
        self.assertEqual((len(flags), len(set(flags))), (49, 49))
        self.assertTrue(all(re.fullmatch(r"[A-Z][A-Z0-9]*", f) for f in flags))
        self.assertTrue(set(captions) <= set(flags))
        self.assertNotIn("NONE", flags)
        usage = _Usage()
        usage.feed(self.report)
        line, = usage.lines
        self.assertIn(("syntax", "NONE"), line)

        cases = [(f"caption {i}", [flag]) for i, flag in enumerate(captions, 1)]
        cases.extend([("captions", captions), ("combined", flags), ("exclusive", ["NONE"])])
        for case, options in cases:
            with self.subTest(case=case):
                src = _REPORT + " " + " ".join(options)
                node, = self.check_listing(src)
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                self.assertEqual(node.keywords, _REPORT.split())
                self.assertEqual(len(node.arguments), len(options))
                start = len(_REPORT) + 1
                for field, flag in zip(node.arguments, options, strict=True):
                    self.check_option(field, flag, (start, start + len(flag)))
                    start += len(flag) + 1
