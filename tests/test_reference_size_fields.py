"""Grade property binding and the two different grids straight from local examples."""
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
class ReferenceSizeFields(unittest.TestCase):
    def test_examples(self):
        visited = set()
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in {"DFM SIZE", "RESOLUTION"}:
                continue
            visited.add(title)
            src, = blocks
            parsed = parse(src, strict=True)
            trees, formatted = [parsed.to_dict()], [SvrfPrinter().emit(parsed)]
            preamble = ""
            if title == "DFM SIZE":
                owner = re.search(r"(?im)^(\w+)\s*=\s*DFM\s+PROPERTY\s+(\w+)\s*\[\s*(\w+)\s*=", src)
                use = re.search(r"(?im)^(\w+)\s*=\s*(DFM\s+SIZE\s+(\w+)\s+(BY\s+(\w+)))\s*$", src)
                self.assertTrue(owner and use)
                self.assertEqual((use[3], use[5]), (owner[1], owner[3]))
                preamble = "LAYER "+owner[2]+" 1\n"
            self.assertFalse(validate_svrf(preamble+src, strict=True, follow_includes=False).diagnostics)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                def run(text, *args):
                    return subprocess.run([exe, "--strict", *args, "-"], input=text.encode(), capture_output=True,
                                          check=True, timeout=20).stdout
                trees.append(json.loads(run(src, "--ast", "--spans")))
                formatted.append(run(src, "--format").decode())
                self.assertEqual(json.loads(run(preamble+src, "--validate", "--no-includes", "--diagnostics")), [])
            for tree in trees:
                if title == "DFM SIZE":
                    driver, out = tree["statements"]
                    prop, = driver["expression"]["modifiers"]
                    self.assertEqual((prop["name"]["value"], offsets(prop["name"])), (owner[3], owner.span(3)))
                    op = out["expression"]
                    self.assertEqual((out["name"], op["op"], offsets(op)), (use[1].upper(), title, use.span(2)))
                    layer, = op["operands"]
                    by, = op["modifiers"]
                    ref, = by["arguments"]
                    self.assertEqual((layer["name"], offsets(layer)), (use[3].upper(), use.span(3)))
                    self.assertEqual((by["kind"], offsets(by)), ("BY", use.span(4)))
                    self.assertEqual((ref["type"], ref["name"], offsets(ref)), ("DfmSizeName", owner[3], use.span(5)))
                else:
                    rows = list(re.finditer(r"(?im)^((PRECISION|RESOLUTION)[ \t]+(\d+))", src))
                    self.assertEqual([r[2].upper() for r in rows], ["PRECISION", "RESOLUTION"])
                    for n, r in zip(tree["statements"], rows, strict=True):
                        self.assertEqual((n["keywords"], offsets(n)), ([r[2].upper()], r.span(1)))
                        arg, = n["arguments"]
                        if r[2].upper() == "RESOLUTION":
                            self.assertEqual((arg["type"], offsets(arg)), ("NumberLiteral", r.span(3)))
                            arg = arg["value"]
                        self.assertEqual(arg, int(r[3]))
            for text in formatted:
                self.assertTrue(parsed.structurally_equal(parse(text, strict=True)))
        self.assertEqual(visited, {"DFM SIZE", "RESOLUTION"})
