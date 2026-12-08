"""Use the histogram command in the reference, not the histogram it prints."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceHistogram(unittest.TestCase):
    def test_histogram_fields_in_worked_deck(self):
        examples = next(v for k, v in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
                        if k == "DFM HISTOGRAM")
        self.assertEqual((len(examples), DECKS["DFM HISTOGRAM"]), (2, (1,)))
        src = examples[0]
        m = re.search(r'(?P<head>DFM\s+HISTOGRAM)\s+(?P<file>"[^"]+")\s+(?P<a>\w+)\s+(?P<b>\w+)'
                      r'\s+(?P<p>PROPERTY\s+(?P<name>"[^"]+"))\s+(?P<cell>BY\s+CELL\s+(?P<flag>ACCUMULATE))'
                      r'\s+(?P<bins>BINS\s+(?P<count>\d+))\s*}', src, re.I)
        self.assertIsNotNone(m)
        inputs = re.findall(r'^\s*\w+\s*=\s*EXT\s+(\w+)\s*<', src, re.M | re.I)
        self.assertEqual(len(inputs), 2)
        declared = "".join(f"LAYER {w} {i}\n" for i, w in enumerate(inputs, 1)) + src
        tree = parse(src, strict=True)
        roots, outputs = [tree.to_dict()], [SvrfPrinter().emit(tree)]
        self.assertFalse(validate_svrf(declared, strict=True, follow_includes=False).diagnostics)
        if exe := os.environ.get("SVRF_NATIVE_EXE"):
            def native(source, *opts):
                run = subprocess.run([exe, "--strict", *opts, "-"], input=source.encode(),
                                     capture_output=True, timeout=30)
                self.assertEqual(run.returncode, 0)
                return run.stdout
            roots.append(json.loads(native(src, "--ast", "--spans")))
            outputs.append(native(src, "--format").decode())
            self.assertEqual(json.loads(native(declared, "--validate", "--diagnostics", "--no-includes")), [])
        for root in roots:
            op, = root["statements"][-1]["body"]
            self.assertEqual((op["op"], offsets(op)), ("DFM HISTOGRAM", (m.start("head"), m.end("bins"))))
            dest, a, b = op["operands"]
            self.assertEqual((dest["type"], dest["value"], offsets(dest)),
                             ("StringLiteral", m["file"][1:-1], m.span("file")))
            for n, key in ((a, "a"), (b, "b")):
                self.assertEqual((n["type"], n["name"], offsets(n)), ("LayerRef", m[key].upper(), m.span(key)))
            for clause, key, kind in zip(op["modifiers"], ("p", "cell", "bins"), ("PROPERTY", "BY CELL", "BINS"), strict=True):
                self.assertEqual((clause["type"], clause["kind"], offsets(clause)), ("GeometryOption", kind, m.span(key)))
            prop, flag, count = [arg for c in op["modifiers"] for arg in c["arguments"]]
            self.assertEqual((prop["type"], prop["value"], offsets(prop)),
                             ("StringLiteral", m["name"][1:-1], m.span("name")))
            self.assertEqual((flag["kind"], flag["arguments"], offsets(flag)), (m["flag"].upper(), [], m.span("flag")))
            self.assertEqual((count["type"], count["value"], offsets(count)),
                             ("NumberLiteral", int(m["count"]), m.span("count")))
        for text in outputs:
            self.assertTrue(tree.structurally_equal(parse(text, strict=True)))
