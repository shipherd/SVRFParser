"""Grade the complete negative worked example against its own source fields."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class NeighborWorkedExample(unittest.TestCase):
    def test_negative_fields(self):
        blocks, = [b for title, b in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if title == "NOT WITH NEIGHBOR"]
        src, = blocks
        rx = (r"(?P<op>NOT\s+WITH\s+NEIGHBOR)\s+(?P<layer>\w+)\s+"
              r"(?P<count>(?P<cop>[<>]=?)\s*(?P<n>\d+))\s+"
              r"(?P<space>SPACE\s+(?P<dist>(?P<dop>[<>]=?)\s*(?P<variable>[A-Z_]\w*)))")
        m, = re.finditer(rx, src, re.I | re.ASCII)
        declared = f"LAYER {m['layer']} 1\nVARIABLE {m['variable']} 1\n"+src
        self.assertFalse(validate_svrf(declared, strict=True, follow_includes=False).diagnostics)
        tree = parse(src, strict=True)
        trees, printed = [tree.to_dict()], [SvrfPrinter().emit(tree)]
        if exe := os.getenv("SVRF_NATIVE_EXE"):
            def run(s, *flags):
                return subprocess.run([exe, "--strict", *flags, "-"], input=s.encode(), capture_output=True,
                                      check=True, timeout=20).stdout
            trees.append(json.loads(run(src,"--ast","--spans")))
            printed.append(run(src,"--format").decode())
            self.assertFalse(json.loads(run(declared,"--validate","--no-includes","--diagnostics")))
        for root in trees:
            n, = [v for v in descendants(root) if v.get("op") == "NOT WITH NEIGHBOR"]
            a, = n["operands"]
            count, = n["constraints"]
            space, = n["modifiers"]
            distance, = space["arguments"]
            self.assertEqual((n["type"],offsets(n),a["name"],offsets(a)), ("DRCOp",m.span(),m["layer"].upper(),m.span("layer")))
            self.assertEqual((space["kind"],offsets(space)), ("SPACE",m.span("space")))
            for bound,key,cmp,value in ((count,"count","cop","n"),(distance,"dist","dop","variable")):
                v = bound["value"]
                self.assertEqual((bound["type"],bound["op"],offsets(bound),offsets(v)),
                                 ("Constraint",m[cmp],m.span(key),m.span(value)))
            self.assertEqual((count["value"]["value"],distance["value"]["name"]), (int(m["n"]),m["variable"].upper()))
        for s in printed:
            self.assertTrue(tree.structurally_equal(parse(s, strict=True)))
