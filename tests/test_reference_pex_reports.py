"""Check PEX report directives, not their external point files or report output."""
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import chapter_blocks, reference_pages


# One-based Examples indices, not the indices of all preformatted text.
_POINT = "PEX Report Point2Point"
_DECKS = {
    _POINT: (5, 6, 9),
    "PEX Report Opens": (1, 3, 5),
    "PEX Report Shorts": (1, 3),
    "PEX Report Netsummary": (1, 2),
    "PEX Report Coupling Capacitance": (1, 3, 5, 7),
}
_MIXED = (1, 3, 7)
_REPORT = re.compile(r"(?im)^[ \t]*PEX[ \t]+REPORT\b")
_POINT_FILE = re.compile(r"(?im)^//[^\r\n]*\bpoint\b[^\r\n]*\binput\b[^\r\n]*\bfile\b")
_WORD = re.compile(r'//[^\r\n]*|"[^"\r\n]*"|\S+')
_NUMBER = re.compile(r"\d+(?:\.\d*)?(?:[eE][+-]?\d+)?")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexReports(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={t.upper() for t in _DECKS}))

    def test_rule_block_inventory(self):
        for title, indices in _DECKS.items():
            with self.subTest(title=title):
                blocks = self.pages[title.upper()]
                marked = [i for i, src in enumerate(blocks, 1) if _REPORT.search(src)]
                expected = sorted((*indices, *_MIXED)) if title == _POINT else list(indices)
                self.assertEqual(marked, expected)
                # Extra preformatted sections describe external data formats.
                commands = [s for s in chapter_blocks(self.root, title) if _REPORT.search(s)]
                self.assertTrue(commands == [blocks[i - 1] for i in expected])
                self.assertEqual([i for i in marked if _POINT_FILE.search(blocks[i - 1])],
                                 list(_MIXED) if title == _POINT else [])

    def test_complete_decks(self):
        for title, indices in _DECKS.items():
            for index in indices:
                with self.subTest(title=title, block=index):
                    self.check_deck(title, self.pages[title.upper()][index - 1])

    def test_point_rule_sections(self):
        for index in _MIXED:
            with self.subTest(block=index):
                block = self.pages[_POINT.upper()][index - 1]
                boundary, = _POINT_FILE.finditer(block)
                self.assertTrue(any(not line.lstrip().startswith("//") and line.strip()
                                    for line in block[boundary.end():].splitlines()))
                self.check_deck(_POINT, block[:boundary.start()])

    def check_field(self, arg, words, i):
        word = words[i]
        raw = word[0]
        self.assertEqual(arg.start_offset, word.start())
        i += 1
        if isinstance(arg, ast.GeometryOption):
            self.assertEqual(arg.kind, raw.upper())
            for child in arg.arguments:
                i = self.check_field(child, words, i)
        elif raw.startswith('"'):
            self.assertIsInstance(arg, ast.StringLiteral)
            self.assertEqual(arg.value, raw[1:-1])
        elif _NUMBER.fullmatch(raw):
            self.assertIsInstance(arg, ast.NumberLiteral)
            self.assertEqual(arg.value, float(raw))
        else:
            self.assertIsInstance(arg, ast.TraceName)
            self.assertEqual(arg.name, raw)
        self.assertEqual(arg.end_offset, words[i - 1].end())
        return i

    def check_deck(self, title, src):
        rows = []
        for line in re.finditer(r"[^\r\n]+", src):
            words = [w for w in _WORD.finditer(src, *line.span()) if not w[0].startswith("//")]
            if not words:
                continue
            # THRESHOLD can continue the report on a new line. Keep the original
            # source and offsets, including the line break, for both parsers.
            if words[0][0].upper() == "THRESHOLD":
                self.assertEqual([w[0].upper() for w in rows[-1][:4]],
                                 ["PEX", "REPORT", "COUPLING", "CAPACITANCE"])
                rows[-1].extend(words)
            else:
                rows.append(words)

        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements), len(rows))
        reports = 0
        for node, words in zip(tree.statements, rows, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
            head = [w[0].upper() for w in words[:2]]
            if head == ["MASK", "SVDB"]:
                self.check_directory(node, words)
                continue
            if head == ["PEX", "REPORT"]:
                reports += 1
                prefix = title.upper().split()
                self.assertEqual([w[0].upper() for w in words[:len(prefix)]], prefix)
                head = prefix
            else:
                self.assertIn(head, (["PEX", "NETLIST"], ["UNIT", "LENGTH"], ["UNIT", "CAPACITANCE"]))
            self.assertEqual(node.keywords, head)
            i = len(head)
            for arg in node.arguments:
                if head[0] == "UNIT" and not _NUMBER.fullmatch(words[i][0]):
                    self.assertIsInstance(arg, ast.GeometryOption)
                if head == ["PEX", "NETLIST"] and not words[i][0].startswith('"'):
                    self.assertIsInstance(arg, ast.GeometryOption)
                i = self.check_field(arg, words, i)
            self.assertEqual(i, len(words))
        self.assertEqual(reports, 1)
        self.check(src)
        if os.getenv("SVRF_NATIVE_EXE"):
            # trees() already reparses both renderings with Python.
            rendered = SvrfPrinter().emit(tree)
            self.assertTrue(json.loads(self.native(rendered, "--strict", "--ast")) == tree.to_dict(False))

    def check_directory(self, node, words):
        self.assertEqual(node.keywords, ["MASK", "SVDB", "DIRECTORY"])
        path, *options = node.arguments
        self.assertIsInstance(path, ast.StringLiteral)
        self.assertTrue(path.value == words[3][0])
        self.assertEqual((path.start_offset, path.end_offset), words[3].span())
        for option, word in zip(options, words[4:], strict=True):
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, option.arguments), (word[0].upper(), []))
            self.assertEqual((option.start_offset, option.end_offset), word.span())
