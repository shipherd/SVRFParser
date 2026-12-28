"""Verify contour fields against the optional external reference listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, validate_svrf
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TITLE = "DFM SPEC CONTOUR"
_HEAD = re.compile(r'\bDFM\s+SPEC\s+CONTOUR\s+("[^"]+")\s+(?:(PROPERTY)\s+)?(\w+)(?:\s+("[^"]+"))?', re.I)
_OUTPUT = re.compile(r'OUTPUT\s+("[^"]+")', re.I)
_BOUND = re.compile(r'([<>!=]=?)\s*([\d.]+)')
_GRID = re.compile(r'(PIX\s+RES|APERTURE)\s+([\d.]+)', re.I)
_ASSIGNMENT = re.compile(r'(?m)^[ \t]*\w+\s*=')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDfmSpecContour(CrossParserChecks):
    def assert_site(self, node, span):
        self.assertEqual((node.start_offset, node.end_offset), span)

    def assert_string(self, node, match, group):
        self.assertIsInstance(node, ast.StringLiteral)
        self.assertEqual(node.value, match[group][1:-1])
        self.assert_site(node, match.span(group))

    def assert_number(self, node, match):
        self.assertIsInstance(node, ast.NumberLiteral)
        self.assertEqual(node.value, float(match[2]))
        self.assert_site(node, match.span(2))

    def test_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={_TITLE})
        counts = ((1, 2, 1), (2, 2, 2, 2, 2, 1), (1, 2, 1))
        for index, (src, sizes) in enumerate(zip(blocks, counts, strict=True), 1):
            with self.subTest(index=index):
                tree, _ = self.trees(src)
                spec, = (n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == _TITLE.split())
                name, input_field, *options = spec.arguments
                head = _HEAD.search(src)
                self.assertIsNotNone(head)
                self.assert_string(name, head, 1)
                if index == 1:
                    self.assertIsNone(head[2])
                    layer = input_field
                else:
                    self.assertEqual(input_field.kind, "PROPERTY")
                    layer, prop = input_field.arguments
                    self.assert_string(prop, head, 4)
                    self.assert_site(input_field, (head.start(2), head.end(4)))
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual(layer.name, head[3].upper())
                self.assert_site(layer, head.span(3))

                end = _ASSIGNMENT.search(src, head.end()).start()
                pos = head.end()
                for size, output in zip(sizes, options[:len(sizes)], strict=True):
                    label, *bounds = output.arguments
                    self.assertEqual((output.kind, len(bounds)), ("OUTPUT", size))
                    match = _OUTPUT.search(src, pos, end)
                    self.assertIsNotNone(match)
                    self.assertFalse(src[pos:match.start()].strip())
                    self.assert_string(label, match, 1)
                    pos = match.end()
                    for bound in bounds:
                        token = _BOUND.search(src, pos, end)
                        self.assertIsNotNone(token)
                        self.assertFalse(src[pos:token.start()].strip())
                        self.assertIsInstance(bound, ast.Constraint)
                        self.assertEqual(bound.op, token[1])
                        self.assert_number(bound.value, token)
                        self.assert_site(bound, token.span())
                        pos = token.end()
                    self.assert_site(output, (match.start(), pos))
                grid = options[len(sizes):]
                self.assertEqual([x.kind for x in grid], ["PIX RES", "APERTURE"] if index == 1 else [])
                for option in grid:
                    token = _GRID.search(src, pos, end)
                    self.assertIsNotNone(token)
                    self.assertFalse(src[pos:token.start()].strip())
                    self.assertEqual(option.kind, " ".join(token[1].upper().split()))
                    value, = option.arguments
                    self.assert_number(value, token)
                    self.assert_site(option, token.span())
                    pos = token.end()
                self.assertFalse(src[pos:end].strip())
                self.assert_site(spec, (head.start(), pos))
                calls = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DFM CONTOUR"]
                self.assertEqual(len(calls), len(sizes))
                for op, output in zip(calls, options):
                    spec_ref, label = op.operands
                    self.assertIsInstance(spec_ref, ast.StringLiteral)
                    self.assertIsInstance(label, ast.TraceName)
                    self.assertEqual(spec_ref.value, name.value)
                    self.assertEqual(label.name, output.arguments[0].value)
                # Only external inputs, not specification names or output labels, are unresolved.
                diagnostics = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                self.assertEqual(len(diagnostics), (1, 4, 2)[index - 1])
                for d in diagnostics:
                    self.assertIn(d.code, {"semantic.reference.undefined", "semantic.reference.scalar_undefined"})
                    self.assertLess(d.start_offset, calls[0].start_offset)
                self.check_diagnostics(src, [(d.code, d.severity, d.start_offset, d.end_offset) for d in diagnostics])
                excerpt = src[head.start():pos]
                self.check_diagnostics(excerpt, [("semantic.reference.undefined", "error",
                                                 head.start(3) - head.start(), head.end(3) - head.start())])
                prefix = (f"LAYER {head[3]} 7\n" if index == 1 else
                          f"LAYER TraceX 7\n{head[3]} = DFM DENSITY TraceX >= 0 WINDOW 4 STEP 2\n")
                self.check(prefix + excerpt)
