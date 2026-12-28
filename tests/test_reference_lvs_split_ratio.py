"""Direct checks against the optional local split ratio listing."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS SPLIT GATE RATIO"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceSplitRatio(CrossParserChecks):
    def test_listing(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={TITLE}))
        src, = pages[TITLE]
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        words = list(re.finditer(r"\S+", src))
        self.assertEqual(node.keywords, TITLE.split())
        self.assertEqual((node.source_text, node.start_offset, node.end_offset),
                         (src.strip(), words[0].start(), words[-1].end()))
        device, prop, value = node.arguments
        component, name, number = words[4:]
        self.assertIsInstance(device, ast.DeviceSelector)
        self.assertIsInstance(device.component_type, ast.TraceName)
        self.assertEqual((device.component_type.name, device.component_subtype), (component.group(), None))
        self.assertIsInstance(prop, ast.FilterProperty)
        self.assertIsInstance(prop.property_name, ast.TraceName)
        self.assertEqual((prop.property_name.name, prop.parameter, prop.constraints), (name.group(), None, []))
        self.assertIsInstance(value, ast.NumberLiteral)
        self.assertEqual(value.value, float(number.group()))
        for field, word in ((device, component), (device.component_type, component), (prop, name),
                            (prop.property_name, name), (value, number)):
            self.assertEqual((field.start_offset, field.end_offset), word.span())
            self.assertEqual(field.source_text, word.group())
