"""Check complete selection and input listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


_TITLES = {"DRC SELECT RDB", "DRC UNSELECT RDB"}
# (operation count, name count) per directive. Block 6 is diagnostic output.
_SHAPES = {1: (), 2: ((1, 1),), 3: ((1, 1), (1, 1)), 4: ((2, 2),), 5: ((2, 1),), 7: ((1, 3), (1, 1))}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDrcRdbSelect(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_TITLES))
        self.assertEqual(pages.keys(), _TITLES)
        for title, blocks in pages.items():
            self.assertEqual(len(blocks), 7)
            with self.subTest(topic=title, block=6):
                report = blocks[5]
                colon = report.index(":")
                with self.assertRaises(ParseError):
                    parse(report, strict=True)
                self.check_diagnostics(report, [("validation.parse_error", "error", colon, colon+1)])
                if os.getenv("SVRF_NATIVE_EXE"):
                    for mode in ("--ast", "--format"):
                        self.native(report, "--strict", mode, rc=1)
            for index, shapes in _SHAPES.items():
                with self.subTest(topic=title, block=index):
                    src = blocks[index-1]
                    _, roots = self.trees(src)
                    rows = list(re.finditer(r"(?im)^[ \t]*(DRC (?:UN)?SELECT RDB)\b([^\r\n]*)", src))
                    self.assertEqual(len(rows), len(shapes))
                    if index in (1, 7):
                        layers = re.findall(r"(?i)\bDENSITY\s+(\w+)", src)
                        self.assertEqual(len(layers), 3 if index == 1 else 4)
                        prefix = "".join(f"LAYER {name} {n}\n" for n, name in enumerate(layers, 10))
                        self.check(prefix + src)
                    else:
                        self.check(src)
                    for root in roots:
                        directives = [n for n in root["statements"] if n["type"] == "Directive"]
                        self.assertEqual(len(root["statements"]), {1: 7, 7: 6}.get(index, len(rows)))
                        for node, row, shape in zip(directives, rows, shapes, strict=True):
                            self.check_selection(node, row, *shape)
                        if index in (1, 7):
                            self.check_outputs(src, root, index)

    def check_selection(self, node, row, operations, names):
        self.assertIn(row[1].upper(), _TITLES)
        self.assertEqual(node["keywords"], row[1].upper().split())
        fields = list(re.finditer(r"\S+", row[2]))
        self.assertEqual(len(fields), operations + names)
        self.assertEqual(offsets(node), (row.start(1), row.start(2) + fields[-1].end()))
        for i, (arg, word) in enumerate(zip(node["arguments"], fields, strict=True)):
            self.assertEqual(offsets(arg), (row.start(2) + word.start(), row.start(2) + word.end()))
            if i < operations:
                self.assertIn(word[0].upper(), {"DEN", "NAR", "DFMRDB"})
                self.assertEqual((arg["type"], arg["kind"], arg["arguments"]),
                                 ("GeometryOption", word[0].upper(), []))
            else:
                self.assertEqual((arg["type"], arg["value"]), ("StringLiteral", word[0]))

    def check_outputs(self, src, root, index):
        pattern = r"(?i)\b(DENSITY|DFM RDB)\s+(\S+)\s+(?:[^\r\n]*?\s(RDB)\s+)?(\S+)"
        rows = list(re.finditer(pattern, src))
        self.assertEqual(len(rows), 5 if index == 1 else 4)
        ops = [n for n in descendants(root) if n["type"] == "DRCOp"]
        for op, row in zip(ops, rows, strict=True):
            self.assertEqual(op["op"], row[1].upper())
            layer, = op["operands"]
            self.assertEqual((layer["type"], layer["name"], offsets(layer)), ("LayerRef", row[2].upper(), row.span(2)))
            if op["op"] == "DENSITY":
                report, = [m for m in op["modifiers"] if m["type"] == "DensityReport"]
                self.assertEqual((report["kind"], report["destination"], offsets(report)),
                                 ("RDB", row[4], (row.start(3), row.end(4))))
            else:
                dest, = [m for m in op["modifiers"] if m["type"] == "RdbDestination"]
                self.assertEqual((dest["value"], offsets(dest)), (row[4], row.span(4)))
