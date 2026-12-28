"""Verify the original count operands and the density listing's layer context."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_DENSITY = "DRC MAXIMUM RESULTS DENSITY"
_TITLES = {"DRC MAXIMUM CELL NAME LENGTH", "DRC MAXIMUM UNATTACHED LABEL WARNINGS", _DENSITY}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDrcLimits(CrossParserChecks):
    def test_limit_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_TITLES))
        self.assertEqual(pages.keys(), _TITLES)
        for title, blocks in pages.items():
            with self.subTest(title=title):
                src, = blocks
                tree, _ = self.trees(src)
                directive, *following = tree.statements
                words = list(re.finditer(r"\S+", src))
                head = title.split()
                count = words[len(head)]
                self.assertEqual([w[0].upper() for w in words[:len(head)]], head)
                self.assertIsInstance(directive, ast.Directive)
                self.assertEqual(directive.keywords, head)
                self.assertEqual((directive.start_offset, directive.end_offset), (words[0].start(), count.end()))
                operand, = directive.arguments
                self.assertIsInstance(operand, ast.NumberLiteral)
                self.assertEqual((operand.value, operand.start_offset, operand.end_offset),
                                 (int(count[0]), *count.span()))
                if title != _DENSITY:
                    self.assertFalse(following)
                    self.check(src)
                    continue
                rule, = following
                label, opening, operation, layer, *_, closing = words[len(head)+1:]
                self.assertEqual((opening[0], operation[0].upper(), closing[0]), ("{", "DENSITY", "}"))
                self.assertIsInstance(rule, ast.RuleCheckBlock)
                self.assertEqual((rule.name, rule.start_offset, rule.end_offset),
                                 (label[0].upper(), label.start(), closing.end()))
                density, = rule.body
                self.assertIsInstance(density, ast.DRCOp)
                self.assertEqual((density.op, density.start_offset), ("DENSITY", operation.start()))
                ref, = density.operands
                self.assertIsInstance(ref, ast.LayerRef)
                self.assertEqual((ref.name, ref.start_offset, ref.end_offset), (layer[0].upper(), *layer.span()))
                self.check_diagnostics(src, [("semantic.reference.undefined", "error", *layer.span())])
                self.check(f'LAYER "{layer[0]}" 71\n' + src)
