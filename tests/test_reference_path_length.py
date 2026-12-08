"""Grade the actual length and option fields without redistributing reference text."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class PathLengthReference(unittest.TestCase):
    def test_whole_examples(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))
        self.assertEqual((DECKS["PATH LENGTH"], len(pages["PATH LENGTH"]),pages["NOT PATH LENGTH"]), ((1,2),2,[]))
        number = r"(?:\d+(?:\.\d*)?|\.\d+)"
        def bound(prefix=""):
            return rf"(?P<{prefix}cmp><=|>=|==|!=|<|>)\s*(?P<{prefix}num>{number})"
        layer = r"(?P<layer>[a-z_]\w*)"
        def native(src, *args):
            return subprocess.run([os.environ["SVRF_NATIVE_EXE"], "--strict", *args, "-"],
                                  input=src.encode(), capture_output=True, check=True, timeout=20).stdout
        for index, src in enumerate(pages["PATH LENGTH"], 1):
            with self.subTest(index=index):
                code = re.sub(r"(?:@|//)[^\r\n]*",lambda m:" "*len(m[0]),src)
                op = r"PATH\s+LENGTH"
                prefix = layer+r"\s+"+op if index==1 else op+r"\s+"+layer
                tail = r"\s+(?P<angular>ANGULAR\s+TOLERANCE\s+(?P<angle>"+bound("a")+"))" if index==2 else ""
                m, = re.finditer(r"\b"+prefix+r"\s+(?P<length>"+bound()+")"+tail,code,re.I)
                if index==1:
                    external, = re.findall(r"=\s*(\w+)\s+AND\s+(\w+)",code,re.I)
                else:
                    external, = re.findall(r"=\s*(\w+)\s+INSIDE\s+CELL",code,re.I)
                    external = (external,)
                declared = "".join(f'LAYER "{name}" {j}\n' for j,name in enumerate(external,1))+src
                self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                tree = parse(src,strict=True)
                roots, formats = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if os.environ.get("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(native(src,"--ast","--spans")))
                    formats.append(native(src,"--format").decode())
                    self.assertTrue(json.loads(native(declared,"--validate","--no-includes","--summary"))["valid"])
                for root in roots:
                    n, = (e for e in descendants(root) if e.get("type")=="DRCOp" and e.get("op")=="PATH LENGTH")
                    x, = n["operands"]
                    c, = n["constraints"]
                    self.assertEqual((offsets(n),x["type"],x["name"],offsets(x)),(m.span(),"LayerRef",m["layer"].upper(),m.span("layer")))
                    checks = [(c,"length","cmp","num")]
                    if index==1:
                        self.assertEqual(n["modifiers"],[])
                    else:
                        f, = n["modifiers"]
                        a, = f["arguments"]
                        self.assertEqual((f["type"],f["kind"],offsets(f)), ("GeometryOption","ANGULAR TOLERANCE",m.span("angular")))
                        checks.append((a,"angle","acmp","anum"))
                    for item,field,cmp,num in checks:
                        val = item["value"]
                        self.assertEqual((item["type"],item["op"],offsets(item),val["type"],val["value"],offsets(val)),
                                         ("Constraint",m[cmp],m.span(field),"NumberLiteral",float(m[num]),m.span(num)))
                for formatted in formats:
                    self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
