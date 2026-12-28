"""Check device recognition examples directly against the optional manual."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_device_fields import missing_device_layers
from tests.reference_worked import reference_pages


_MATCHES = {
    "LVS SELECT DEVICE BY SEED LAYER": (True, True, False),
    "LVS UNSELECT DEVICE BY SEED LAYER": (False, False, True),
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsDeviceSelection(CrossParserChecks):
    def test_worked_blocks(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_MATCHES))
        for head, matches in _MATCHES.items():
            with self.subTest(topic=head, block=1):
                src = pages[head][0]
                tree, _ = self.trees(src)
                *devices, directive = tree.statements
                self.assertTrue(all(isinstance(d, ast.Device) for d in devices))
                self.assertIsInstance(directive, ast.Directive)
                self.assertEqual(directive.keywords, head.split())
                layer, = directive.arguments
                self.assertIsInstance(layer, ast.LayerRef)
                row = re.search(r"(?im)^[ \t]*(" + re.escape(head) + r")[ \t]+(\w+)", src)
                self.assertIsNotNone(row)
                self.assertEqual((directive.start_offset, directive.end_offset), (row.start(1), row.end(2)))
                self.assertEqual((layer.start_offset, layer.end_offset), row.span(2))
                self.assertEqual(layer.name, row[2].upper())
                self.assertEqual(tuple(d.seed_layer == layer.name for d in devices), matches)

                # These excerpts do not include the referenced layer declarations.
                expected = missing_device_layers(src, len(matches))
                expected.append(("semantic.reference.undefined", "error", *row.span(2)))
                self.check_diagnostics(src, expected)
