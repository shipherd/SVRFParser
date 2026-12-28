"""Check DFM CLASSIFY spans in the unmodified local reference blocks."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


OP = "DFM CLASSIFY"
_COMMAND = re.compile(
    r'\bDFM\s+CLASSIFY\s+(?P<layer>\w+)\s+'
    r'(?P<fields>PROPERTY(?P<labels>(?:\s+"[^"]+")+)\s+'
    r'(?P<comparison>RELATIVE\s+(?P<number>[\d.]+)))'
    r'(?P<flags>(?:\s+(?:NOHIER|FLOATVAL))*)', re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class DfmClassifyReference(CrossParserChecks):
    def test_property_and_flag_boundaries(self):
        (_, blocks), = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={OP})
        self.assertEqual(len(blocks), 2)
        for index, src in enumerate(blocks, 1):
            with self.subTest(index=index):
                expected, = _COMMAND.finditer(src)
                labels = list(re.compile(r'"[^"]+"').finditer(src, *expected.span("labels")))
                self.assertEqual(len(labels), index)
                _, trees = self.trees(src)
                for tree in trees:
                    op, = (n for n in descendants(tree) if n.get("op") == OP)
                    self.assertEqual(offsets(op), expected.span())
                    layer, = op["operands"]
                    self.assertEqual((layer["type"], offsets(layer)), ("LayerRef", expected.span("layer")))
                    props, *flags = op["modifiers"]
                    self.assertEqual((props["kind"], offsets(props)), ("PROPERTY", expected.span("fields")))
                    *names, comparison = props["arguments"]
                    self.assertEqual([(n["type"], offsets(n)) for n in names],
                                     [("DfmPropertyLabel", m.span()) for m in labels])
                    self.assertEqual((comparison["kind"], offsets(comparison)),
                                     ("RELATIVE", expected.span("comparison")))
                    value, = comparison["arguments"]
                    self.assertEqual(offsets(value), expected.span("number"))
                    self.assertEqual([f["kind"] for f in flags], expected["flags"].upper().split())
