"""Compare the complete local pitch example against its own source, not another parser."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest
from decimal import Decimal

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePitch(unittest.TestCase):
    def test_complete_example(self):
        source, = next(blocks for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
                       if title == "DFM PITCH")
        syntax = re.compile(r"(\w+)\s*=\s*(DFM\s+PITCH\s+(\w+)\s+(\w+)\s+"
                            r"(MINWIDTH\s+([\d.]+))\s+(MINSPACE\s+([\d.]+))\s+(HORIZONTAL|VERTICAL))\b", re.I)
        m, = syntax.finditer(source)
        root = parse(source, strict=True)
        trees, formats = [root.to_dict()], [SvrfPrinter().emit(root)]
        self.assertFalse(validate_svrf(source, strict=True, follow_includes=False).diagnostics)
        if exe := os.getenv("SVRF_NATIVE_EXE"):
            def run(*args):
                return subprocess.run([exe,"--strict",*args,"-"],input=source.encode(),capture_output=True,
                                      check=True,timeout=20).stdout
            trees.append(json.loads(run("--ast","--spans")))
            formats.append(run("--format").decode())
            self.assertEqual(json.loads(run("--validate","--no-includes","--diagnostics")),[])
        for t in trees:
            a, = (x for x in t["statements"] if x["type"] == "LayerAssignment")
            op = a["expression"]
            self.assertEqual((a["name"],op["op"],offsets(op),op["constraints"]),(m[1].upper(),"DFM PITCH",m.span(2),[]))
            self.assertEqual([(x["type"],x["name"],offsets(x)) for x in op["operands"]],
                             [("LayerRef",m[k].upper(),m.span(k)) for k in (3,4)])
            self.assertEqual([(f["kind"],offsets(f)) for f in op["modifiers"]],
                             [(m[k].split()[0].upper(),m.span(k)) for k in (5,7,9)])
            for f,k in zip(op["modifiers"][:2],(6,8),strict=True):
                n, = f["arguments"]
                self.assertEqual((n["type"],Decimal(str(n["value"])),offsets(n)),("NumberLiteral",Decimal(m[k]),m.span(k)))
            self.assertEqual(op["modifiers"][-1]["arguments"],[])
            rule = t["statements"][-1]
            self.assertEqual((rule["type"],[x["op"] for x in rule["body"]]),("RuleCheckBlock",["COPY","DFM RDB"]))
            self.assertEqual(rule["body"][1]["operands"][0]["name"],m[1].upper())
        for formatted in formats:
            self.assertTrue(root.structurally_equal(parse(formatted,strict=True)))
