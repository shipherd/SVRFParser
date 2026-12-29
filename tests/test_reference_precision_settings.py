"""Check measurement and input precision against the optional local reference."""

import os
from fractions import Fraction
from pathlib import Path
import unittest
from unittest.mock import patch

from svrf_parser import ast
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, reference_pages
from tests.test_reference_layout_paths import rows


_RULE = "PRECISION"
_INPUT = "LAYOUT PRECISION"
_MAG = "LAYOUT MAGNIFY"
_SEVERITY = "LAYOUT INPUT EXCEPTION SEVERITY"
_RESULTS = "DRC MAGNIFY RESULTS"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePrecisionSettings(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={_RULE, _INPUT, _RESULTS}))
        cls.base, cls.explicit, cls.auto, cls.reduced = pages[_RULE]
        cls.layout, cls.layout_auto = pages[_INPUT]
        cls.results = [pages[_RESULTS][i - 1] for i in DECKS[_RESULTS]]

    def site(self, node, src, first, last=None):
        start, end = first.start(), (last or first).end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertTrue(node.source_text == src[start:end])
        for pos, line, col in ((start, node.line, node.col), (end, node.end_line, node.end_col)):
            self.assertEqual((line, col), (1 + src.count("\n", 0, pos), pos - src.rfind("\n", 0, pos)))

    def precision(self, node, src, fields):
        self.assertIn(len(fields), (1, 2))
        for i, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
            if word[0].startswith("$"):
                self.assertIs(type(arg), str)
                self.assertEqual(arg, word[0])
            else:
                kind = float if len(fields) == 1 and "." in word[0] else int
                self.assertIs(type(arg), kind)
                self.assertEqual(arg, kind(word[0]))
                self.assertGreater(arg, 0)
            self.site(node.argument_site(i), src, word)
        expected = node.keywords + [word[0] for word in fields]
        self.assertEqual(SvrfPrinter().emit(node).split(), expected)

    def settings(self, src, *heads):
        tree, _ = self.trees(src)
        for node, words, head in zip(tree.statements, rows(src), heads, strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, head.split())
            self.assertEqual([w[0].upper() for w in words[:len(node.keywords)]], node.keywords)
            self.site(node, src, words[0], words[-1])
            fields = words[len(node.keywords):]
            if head in (_RULE, _INPUT):
                self.precision(node, src, fields)
            elif head == _SEVERITY:
                key, level = node.arguments
                label, number = fields
                self.assertIsInstance(key, ast.LayerRef)
                self.assertTrue(key.name == label[0].upper())
                self.site(key, src, label)
                self.number(level, src, number)
            else:
                factor, = node.arguments
                word, = fields
                if word[0].upper() == "AUTO":
                    self.assertIsInstance(factor, ast.GeometryOption)
                    self.assertEqual((factor.kind, factor.arguments), ("AUTO", []))
                    self.site(factor, src, word)
                else:
                    self.number(factor, src, word)
        return tree.statements

    def number(self, node, src, word):
        self.assertIsInstance(node, ast.NumberLiteral)
        self.assertEqual(node.value, int(word[0]))
        self.site(node, src, word)

    def check_grid(self, src, step):
        # One database unit is representable; half a unit must fail at the distance.
        probe = f"\nWhole = SIZE 1 BY {step}\nHalf = SIZE 1 BY {step / 2}"
        self.check(src + probe, "semantic.size.precision", str(step / 2))

    def test_input_precision_does_not_set_measurement_grid(self):
        rule, = self.settings(self.base, _RULE)
        layout, = self.settings(self.layout, _INPUT)
        self.assertEqual(layout.arguments[0] % (2 * rule.arguments[0]), 0)
        self.check_grid(self.layout, 1 / rule.arguments[0])

    def test_explicit_and_automatic_magnification(self):
        # The two topics share one identical listing.
        self.assertTrue(self.auto == self.layout_auto)
        _, rule, factor = self.settings(self.explicit, _SEVERITY, _RULE, _MAG)
        target, original, auto = self.settings(self.auto, _RULE, _INPUT, _MAG)
        layout, measured, reduced = self.settings(self.reduced, _INPUT, _RULE, _MAG)
        self.assertEqual(auto.arguments[0].kind, "AUTO")
        self.assertEqual(rule.arguments, target.arguments)
        self.assertEqual(measured.arguments, target.arguments)
        self.assertEqual(layout.arguments, original.arguments)
        scale, = target.arguments
        physical, = original.arguments
        self.assertEqual(factor.arguments[0].value * physical, scale)
        self.assertEqual(2 * reduced.arguments[0].value * physical, scale)
        for src in (self.explicit, self.auto, self.reduced):
            self.check_grid(src, 1 / scale)

    def test_nonintegral_ratio_and_named_operands(self):
        # Isolate the rule setting from a complete listing, not the output setting.
        (command, denominator, numerator), = (
            row for src in self.results for row in rows(src)
            if len(row) == 3 and row[0][0].upper() == _RULE
        )
        d, n = int(denominator[0]), int(numerator[0])
        self.assertNotEqual(n % d, 0)
        # The input grid admits half a rule DBU, so using it here would hide the error.
        layout = f"LAYOUT PRECISION {d} {2 * n}"
        literal = command.string[command.start():numerator.end()]
        named = "PRECISION ${SVRF_REF_DEN} $SVRF_REF_NUM"
        decimal = str(n / d)
        variants = {
            "ratio": literal + "\n" + layout,
            "decimal": f"PRECISION {decimal}\nLAYOUT PRECISION {2 * n / d}",
            "named": named + "\n" + layout,
        }
        with patch.dict(os.environ, {"SVRF_REF_DEN": str(d), "SVRF_REF_NUM": str(n)}):
            for form, src in variants.items():
                with self.subTest(form=form):
                    self.settings(src, _RULE, _INPUT)
                    if form != "decimal":
                        self.check_grid(src, d / n)
                        continue
                    # The generated decimal can differ from the manual's exact ratio.
                    # V2 checks the actual scale and distance spellings.
                    expected = []
                    for name, distance in (("Whole", str(d / n)), ("Half", str((d / n) / 2))):
                        src += f"\n{name} = SIZE 1 BY "
                        start = len(src)
                        src += distance
                        if (Fraction(decimal) * Fraction(distance)).denominator != 1:
                            expected.append(("semantic.size.precision", "error", start, len(src)))
                    self.check_diagnostics(src, expected)
