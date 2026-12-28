"""Verify the optional fill space group listing in its original source buffer."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TITLE = "DFM SPEC FILL SPACEGROUP"
_DECL = re.compile(r'(?im)^[ \t]*(DFM\s+SPEC\s+FILL\s+SPACEGROUP)\s+("[^"]+")')
_SPACING = re.compile(r"(?im)^[ \t]*(SPACE(?:XY)?)\s+(?:INTERIOR\s+)?([\d.]+)(?:\s+([\d.]+))?\s+(\w+)")
_USE = re.compile(r"(?im)^[ \t]*(SPACEGROUP)\s+(\w+)")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDfmSpecSpacegroup(CrossParserChecks):
    def test_worked_deck(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={_TITLE})
        src, = blocks
        tree, _ = self.trees(src)
        first, second, *shapes, plan = tree.statements[:6]
        rows = list(_SPACING.finditer(src))
        self.assertEqual(len(rows), 8)
        names = set()
        for spec, header, clauses in zip((first, second), _DECL.finditer(src), (rows[:3], rows[3:5]), strict=True):
            self.assertIsInstance(spec, ast.Directive)
            self.assertEqual(spec.keywords, _TITLE.split())
            self.assertEqual((spec.start_offset, spec.end_offset), (header.start(1), clauses[-1].end(4)))
            name, *rules = spec.arguments
            self.assertIsInstance(name, ast.StringLiteral)
            self.assertEqual((name.value, name.start_offset, name.end_offset), (header[2][1:-1], *header.span(2)))
            names.add(name.value.upper())
            for rule, row in zip(rules, clauses, strict=True):
                self.assertIsInstance(rule, ast.GeometryOption)
                self.assertEqual((rule.kind, rule.start_offset, rule.end_offset), (row[1].upper(), row.start(1), row.end(4)))
                *values, layer = rule.arguments
                indices = (2, 3) if rule.kind == "SPACEXY" else (2,)
                for value, index in zip(values, indices, strict=True):
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual((value.value, value.start_offset, value.end_offset), (float(row[index]), *row.span(index)))
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual((layer.name, layer.start_offset, layer.end_offset), (row[4].upper(), *row.span(4)))
        self.assertEqual(len(names), 2)
        self.assertEqual([(n.kind, n.variant) for n in shapes], [("FILL", "SHAPE")] * 3)
        self.assertEqual((plan.kind, plan.variant), ("FILL", ""))
        uses = [n for n in plan.body if n.keywords == ["SPACEGROUP"]]
        self.assertEqual(len(uses), 6)
        for use, match in zip(uses, _USE.finditer(src), strict=True):
            ref, = use.arguments
            self.assertEqual((use.start_offset, use.end_offset), (match.start(1), match.end(2)))
            self.assertEqual((ref.name, ref.start_offset, ref.end_offset), (match[2].upper(), *match.span(2)))
            self.assertIn(ref.name, names)
        self.assertEqual([stmt.expression.op for stmt in tree.statements[6:]], ["DFM FILL"] * 4)
        self.check_diagnostics(src, [("semantic.reference.undefined", "warning", *row.span(4))
                                     for row in rows], strict=False)
        layers = sorted({row[4] for row in rows})
        self.check("".join(f"LAYER {name} {i}\n" for i, name in enumerate(layers, 1)) + src)
