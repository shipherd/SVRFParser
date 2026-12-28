"""Check language controls in the optional SVRF reference without executing them."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.modifiers import QuotedScalar
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import chapter_blocks, reference_pages


QUOTED = ("SVRF VERSION", "SVRF MESSAGE", "TITLE", "SVRF FDI OPTIONS", "SVRF DBDIFF OPTIONS")
TOPICS = (*QUOTED, "SVRF ERROR", "UNIT INDUCTANCE")
HENRIES_PER_UNIT = {
    "H": 1.0, "MH": 1e-3, "UH": 1e-6, "NH": 1e-9, "PH": 1e-12, "FH": 1e-15, "AH": 1e-18,
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLanguageControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.examples = {title: src for title, (src,) in reference_pages(cls.root, titles=TOPICS)}

    def test_standalone_validation(self):
        # A version mismatch or a triggered ERROR is a runtime outcome, not invalid syntax.
        for title in TOPICS:
            with self.subTest(title=title):
                self.check(self.examples[title])

    def directive_value(self, node, title, span):
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.start_offset, node.end_offset), span)
        self.assertIsNone(node.property_block)
        words = title.split()
        # ERROR is a secondary keyword; the other qualifiers are positional scalars.
        head_size = 2 if title in {"SVRF ERROR", "UNIT INDUCTANCE"} else 1
        self.assertEqual(node.keywords, words[:head_size])
        self.assertEqual(len(node.arguments), len(words) - head_size + 1)
        self.assertEqual(node.arguments[:-1], words[head_size:])
        return node.arguments[-1]

    def check_quoted(self, node, title, src):
        row = re.search(rf'(?im)^{title}[ \t]+"([^"\r\n]+)"$', src)
        self.assertIsNotNone(row)
        value = self.directive_value(node, title, row.span())
        self.assertIsInstance(value, QuotedScalar)
        self.assertEqual(value, row[1])

    def test_quoted_controls(self):
        for title in QUOTED:
            with self.subTest(title=title):
                src = self.examples[title]
                tree, _ = self.trees(src)
                node, = tree.statements
                self.check_quoted(node, title, src)

    def test_guarded_error(self):
        src = self.examples["SVRF ERROR"]
        guard = re.fullmatch(r"(?i)#ifndef[ \t]+(\w+)\n[^\n]+\n#endif", src)
        self.assertIsNotNone(guard)
        tree, _ = self.trees(src)
        condition, = tree.statements
        self.assertIsInstance(condition, ast.IfDef)
        self.assertEqual((condition.start_offset, condition.end_offset), guard.span())
        self.assertEqual(condition.name, guard[1].upper())
        self.assertTrue(condition.negated)
        self.assertIsNone(condition.value)
        self.assertEqual(condition.else_body, [])
        error, = condition.then_body
        self.check_quoted(error, "SVRF ERROR", src)

    def test_equivalent_inductance_units(self):
        title = "UNIT INDUCTANCE"
        src = self.examples[title]
        named, numeric = re.finditer(rf"(?im)^{title}[ \t]+(\S+)$", src)
        tree, _ = self.trees(src)
        first, second = tree.statements
        symbol = self.directive_value(first, title, named.span())
        scale = self.directive_value(second, title, numeric.span())
        self.assertIsInstance(symbol, ast.GeometryOption)
        self.assertEqual((symbol.kind, symbol.arguments), (named[1].upper(), []))
        self.assertIsInstance(scale, ast.NumberLiteral)
        self.assertEqual(scale.value, float(numeric[1]))
        self.assertEqual(scale.value, HENRIES_PER_UNIT[symbol.kind])

    def test_layout_system_fdi_options(self):
        blocks = chapter_blocks(self.root, "Layout System")
        # These are prose listings, not numbered worked examples. Listing 2 has an ellipsis.
        self.assertIn("...", blocks[1])
        for index in (1, 3):
            with self.subTest(listing=index):
                src = blocks[index - 1]
                tree, _ = self.trees(src)
                node, = tree.statements
                self.check_quoted(node, "SVRF FDI OPTIONS", src)
                self.check(src)
