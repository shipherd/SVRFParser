"""Verify the intact worked directional sizing examples against the printed fields."""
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
class ReferenceDirectionalSizing(unittest.TestCase):
    def test_examples(self):
        hits = {}
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in {"GROW", "SHRINK"}:
                continue
            src, = blocks
            assignment = re.match(r"(\w+)\s*=\s*((GROW|SHRINK)\s+(\w+)((?:\s+(?:TOP|LEFT|RIGHT|BOTTOM)\s+BY\s+[\d.]+)+))", src, re.I)
            self.assertIsNotNone(assignment)
            self.assertEqual(assignment[3].upper(), title)
            clauses = list(re.compile(r"(TOP|LEFT|RIGHT|BOTTOM)\s+BY\s+([\d.]+)", re.I).finditer(src, *assignment.span(5)))
            hits[title] = len(clauses)
            parsed = parse(src, strict=True)
            trees, formatted = [parsed.to_dict()], [SvrfPrinter().emit(parsed)]
            preamble = "LAYER " + assignment[4] + " 1\n"
            self.assertFalse(validate_svrf(preamble+src, strict=True, follow_includes=False).diagnostics)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                def run(text, *args):
                    return subprocess.run([exe, "--strict", *args, "-"], input=text.encode(), capture_output=True,
                                          check=True, timeout=20).stdout
                trees.append(json.loads(run(src, "--ast", "--spans")))
                formatted.append(run(src, "--format").decode())
                self.assertEqual(json.loads(run(preamble+src, "--validate", "--no-includes", "--diagnostics")), [])
            for tree in trees:
                stmt, = tree["statements"]
                op = stmt["expression"]
                self.assertEqual((stmt["name"], op["op"], offsets(op), op["constraints"]),
                                 (assignment[1].upper(), title, assignment.span(2), []))
                layer, = op["operands"]
                self.assertEqual((layer["type"], layer["name"], offsets(layer)),
                                 ("LayerRef", assignment[4].upper(), assignment.span(4)))
                self.assertEqual(len(op["modifiers"]), 2*len(clauses))
                for direction, (key, n), m in zip(op["modifiers"][::2], op["modifiers"][1::2], clauses, strict=True):
                    self.assertEqual((direction, key, n["type"], n["value"], offsets(n)),
                                     (m[1].upper(), "BY", "NumberLiteral", float(m[2]), m.span(2)))
            for text in formatted:
                self.assertTrue(parsed.structurally_equal(parse(text, strict=True)))
        self.assertEqual(hits, {"GROW": 2, "SHRINK": 2})
