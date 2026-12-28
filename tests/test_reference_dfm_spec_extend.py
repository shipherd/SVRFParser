"""Source-field checks for the optional local DFM extension examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_TITLE = "DFM SPEC EXTEND"
_START = re.compile(r"(?im)^\s*(DFM\s+SPEC\s+EXTEND)\s+(\w+)")
_USE = re.compile(r"(?im)^[ \t]*(\w+)\s*=\s*(DFM\s+EXTEND\s+(\w+)(?:[ \t]+(COLOR_[AB]))?)")
_LAYERS = {"EXTEND_REGION", "BLOCKER", "EXTENDABLE", "REFERENCE"}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDfmSpecExtend(CrossParserChecks):
    def check_fields(self, src, spec, end):
        head = _START.search(src)
        self.assertIsInstance(spec, ast.Directive)
        self.assertEqual(spec.keywords, _TITLE.split())
        name, *options = spec.arguments
        self.assertIsInstance(name, ast.TraceName)
        self.assertEqual((name.name, name.start_offset, name.end_offset), (head[2], *head.span(2)))
        # Match each keyword and value against the next token in the original
        # buffer, including the boundaries of the enclosing color and spacing fields.
        words = iter(re.compile(r"\S+").finditer(src, head.end(), end))
        layers = []
        numbers = 0

        def check_option(option):
            nonlocal numbers
            self.assertIsInstance(option, ast.GeometryOption)
            keyword = [next(words) for _ in option.kind.split()]
            self.assertEqual([m[0].upper() for m in keyword], option.kind.split())
            self.assertEqual(option.start_offset, keyword[0].start())
            last = keyword[-1].end()
            if option.kind in {"COLOR_A", "COLOR_B"}:
                self.assertEqual(len(option.arguments), 6)
                for child in option.arguments:
                    check_option(child)
                    last = child.end_offset
            elif option.kind in {"HORIZONTAL", "VERTICAL", "GAP", "GAP ONLY"}:
                self.assertEqual(option.arguments, [])
            else:
                atom, *rest = option.arguments
                token = next(words)
                self.assertEqual((atom.start_offset, atom.end_offset), token.span())
                last = token.end()
                if option.kind in _LAYERS:
                    self.assertIsInstance(atom, ast.LayerRef)
                    self.assertEqual(atom.name, token[0].upper())
                    layers.append(atom)
                else:
                    self.assertIsInstance(atom, ast.NumberLiteral)
                    self.assertEqual(atom.value, float(token[0]))
                    numbers += 1
                if option.kind in {"SPACE", "SC_SPACE", "DC_SPACE"}:
                    extend, = rest
                    self.assertEqual(extend.kind, "EXTEND BY")
                    check_option(extend)
                    last = extend.end_offset
                else:
                    self.assertFalse(rest)
            self.assertEqual(option.end_offset, last)

        for option in options:
            check_option(option)
        self.assertIsNone(next(words, None))
        self.assertEqual((spec.start_offset, spec.end_offset), (head.start(1), options[-1].end_offset))
        return layers, numbers

    def test_worked_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={_TITLE})
        counts = ((4, 3, 1), (5, 12, 2), (3, 0, 1), (1, 0, 1))
        for index, (src, expected) in enumerate(zip(blocks, counts, strict=True), 1):
            with self.subTest(block=index):
                tree, _ = self.trees(src)
                spec, *outputs = tree.statements
                uses = list(_USE.finditer(src))
                layers, numbers = self.check_fields(src, spec, uses[0].start())
                self.assertEqual((len(layers), numbers, len(outputs)), expected)
                for stmt, use in zip(outputs, uses, strict=True):
                    op = stmt.expression
                    self.assertEqual((op.op, op.start_offset, op.end_offset), ("DFM EXTEND", *use.span(2)))
                    name, = op.operands
                    self.assertEqual((name.name, name.start_offset, name.end_offset), (use[3], *use.span(3)))
                    self.assertEqual(name.name.upper(), spec.arguments[0].name.upper())
                    self.assertEqual([f.kind for f in op.modifiers], [use[4].upper()] if use[4] else [])
                self.check_diagnostics(src, [("semantic.reference.undefined", "warning", n.start_offset, n.end_offset)
                                             for n in layers], strict=False)
                names = sorted({n.name for n in layers})
                self.check("".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1)) + src)
