"""Verify complete variation tables against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PARASITIC VARIATION"
HEAD = re.compile(r"\bPARASITIC\s+VARIATION\s+(\w+)\s+(WIDTH|SHEET|RHO)\b", re.I)
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
BOUND = re.compile(rf"([<>]=?)\s*({NUMBER})")
FIELD = re.compile(rf"\s*(SPACE|DRAWN_WIDTH|VALUE)\s*((?:[<>]=?\s*{NUMBER}\s*)+|{NUMBER})", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceParasiticVariationTests(CrossParserChecks):
    def test_complete_tables(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={TITLE}))
        self.assertEqual(set(pages), {TITLE})
        src = pages[TITLE][0]
        tree, _ = self.trees(src)
        matches = list(HEAD.finditer(src))
        self.assertEqual([m[2].upper() for m in matches], ["WIDTH", "SHEET", "RHO"])
        diagnostics = []
        for index, (node, match) in enumerate(zip(tree.statements, matches, strict=True)):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, TITLE.split())
            layer, prop = node.arguments
            self.assertIsInstance(layer, ast.LayerRef)
            self.assertEqual(layer.name, match[1].upper())
            self.assertEqual((layer.start_offset, layer.end_offset), match.span(1))
            end = matches[index+1].start() if index+1 < len(matches) else len(src)
            end = len(src[:end].rstrip())
            self.assertEqual((node.start_offset, node.end_offset), (match.start(), end))
            self.assertIsInstance(prop, ast.GeometryOption)
            self.assertEqual((prop.kind, prop.start_offset, prop.end_offset), (match[2].upper(), match.start(2), end))
            self.assertEqual([f.kind for f in prop.arguments], ["SPACE", "DRAWN_WIDTH", "VALUE"] * 2)
            pos = match.end()
            for field in prop.arguments:
                token = FIELD.match(src, pos, end)
                self.assertIsNotNone(token)
                self.assertIsInstance(field, ast.GeometryOption)
                self.assertEqual(field.kind, token[1].upper())
                pos = len(src[:token.end()].rstrip())
                self.assertEqual((field.start_offset, field.end_offset), (token.start(1), pos))
                if field.kind == "VALUE":
                    value, = field.arguments
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual(value.value, float(token[2]))
                    self.assertEqual((value.start_offset, value.end_offset), token.span(2))
                else:
                    bounds = list(BOUND.finditer(src, token.start(2), pos))
                    self.assertIn(len(bounds), (1, 2))
                    for bound, raw in zip(field.arguments, bounds, strict=True):
                        self.assertIsInstance(bound, ast.Constraint)
                        self.assertEqual((bound.op, bound.start_offset, bound.end_offset),
                                         (raw[1], raw.start(), raw.end()))
                        self.assertIsInstance(bound.value, ast.NumberLiteral)
                        self.assertEqual(bound.value.value, float(raw[2]))
                        self.assertEqual((bound.value.start_offset, bound.value.end_offset), raw.span(2))
            self.assertEqual(pos, end)
            for code in ("semantic.reference.undefined", "semantic.pex.variation_model"):
                diagnostics.append((code, "error", *match.span(1)))
        self.check_diagnostics(src, diagnostics)
