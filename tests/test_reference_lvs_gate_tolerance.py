"""Direct checks of gate tolerance listings in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS RECOGNIZE GATES TOLERANCE"
WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceGateTolerance(CrossParserChecks):
    def test_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={TITLE}))
        expected = (
            (("SERIES",),), (("SERIES", "PARALLEL"),), ((),),
            (("PARALLEL",), ("SERIES",)), (("STRING", "SERIES"),),
            (("STRING", "SERIES", "PARALLEL"),), (("STRING",),),
        )
        for index, (src, rows) in enumerate(zip(pages[TITLE], expected, strict=True), 1):
            with self.subTest(index=index):
                self.check(src)
                tree, _ = self.trees(src)
                lines = list(re.finditer(r"[^\r\n]+", src))
                for j, (node, line, modes) in enumerate(zip(tree.statements, lines, rows, strict=True)):
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual(node.source_text, line.group().strip())
                    words = list(WORD.finditer(src, line.start(), line.end()))
                    device, prop, *tail = node.arguments
                    self.assertIsInstance(device, ast.DeviceSelector)
                    self.assertIsInstance(prop, ast.FilterProperty)
                    self.assertIsNone(prop.parameter)
                    selector, name = words[4:6]
                    self.assertEqual((device.start_offset, device.end_offset), selector.span())
                    self.assertEqual((prop.start_offset, prop.end_offset), name.span())
                    self.assertEqual(prop.property_name.name, name.group())
                    primitive, _, subtype = selector.group().partition("(")
                    self.assertEqual(device.component_type.name, primitive)
                    if (index, j) == (4, 1):
                        model = device.component_subtype
                        self.assertIsInstance(model, ast.TraceName)
                        self.assertEqual(model.name, subtype.removesuffix(")"))
                        self.assertEqual((model.start_offset, model.end_offset),
                                         (selector.start() + len(primitive) + 1, selector.end() - 1))
                    else:
                        self.assertIsNone(device.component_subtype)
                    if modes:
                        self.assertEqual(tuple(a.kind for a in tail), modes)
                    if "STRING" in modes:
                        for field, word in zip(tail, words[6:], strict=True):
                            self.assertEqual(field.arguments, [])
                            self.assertEqual((field.start_offset, field.end_offset), word.span())
                    else:
                        if modes:
                            self.assertEqual([len(a.arguments) for a in tail], [1] * len(modes))
                        values = [a.arguments[0] for a in tail] if modes else tail
                        for value, word in zip(values, words[7::2] if modes else words[6:], strict=True):
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(word.group()))
                            self.assertEqual((value.start_offset, value.end_offset), word.span())
