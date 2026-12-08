"""Check the three intact worked EXTENTS blocks without shipping reference text."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceExtents(unittest.TestCase):
    def test_modes_values_and_locations(self):
        blocks = next(bs for title, bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if title == "EXTENTS")
        found = []
        for src in blocks:
            assignment = re.compile(r"^(\w+)\s*=\s*(EXTENTS\s+(\w+)\s+"
                                    r"((CENTERS)(?:[ \t]+([\d.]+))?|(INSIDE OF LAYER)\s+(\w+)))",
                                    re.I | re.M).search(src)
            self.assertIsNotNone(assignment)
            mode = (assignment[5] or assignment[7]).upper()
            found.append((mode, bool(assignment[6])))
            defs = "LAYER "+assignment[3]+" 1\n"
            if assignment[8]:
                defs += "LAYER "+assignment[8]+" 2\n"
            parsed = parse(src, strict=True)
            trees, texts = [parsed.to_dict()], [SvrfPrinter().emit(parsed)]
            self.assertFalse(validate_svrf(defs+src, strict=True, follow_includes=False).diagnostics)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                def run(text, *flags):
                    return subprocess.run([exe, "--strict", *flags, "-"], input=text.encode(),
                                          capture_output=True, check=True, timeout=20).stdout
                trees.append(json.loads(run(src, "--ast", "--spans")))
                texts.append(run(src, "--format").decode())
                self.assertEqual(json.loads(run(defs+src, "--validate", "--no-includes", "--diagnostics")), [])
            for tree in trees:
                stmt = tree["statements"][0]
                op = stmt["expression"]
                self.assertEqual((stmt["name"], op["op"], offsets(op), op["constraints"]),
                                 (assignment[1].upper(), "EXTENTS", assignment.span(2), []))
                layer, = op["operands"]
                field, = op["modifiers"]
                self.assertEqual((layer["name"], offsets(layer)), (assignment[3].upper(), assignment.span(3)))
                self.assertEqual((field["type"], field["kind"], offsets(field)),
                                 ("GeometryOption", mode, assignment.span(4)))
                if assignment[6] or assignment[8]:
                    value, = field["arguments"]
                    expected = (("NumberLiteral", float(assignment[6]), assignment.span(6)) if assignment[6] else
                                ("LayerRef", assignment[8].upper(), assignment.span(8)))
                    self.assertEqual((value["type"], value.get("value", value.get("name")), offsets(value)), expected)
                else:
                    self.assertEqual(field["arguments"], [])
            for printed in texts:
                self.assertTrue(parsed.structurally_equal(parse(printed, strict=True)))
        self.assertEqual(found, [("CENTERS", False), ("CENTERS", True), ("INSIDE OF LAYER", False)])
