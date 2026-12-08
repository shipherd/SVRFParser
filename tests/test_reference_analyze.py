"""Check the local whole ANALYZE examples against fields read from their source."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceAnalyze(unittest.TestCase):
    def test_complete_operations(self):
        blocks = next(bs for t,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if t=="DFM ANALYZE")
        selected = tuple(i for i,s in enumerate(blocks,1) if re.search(r"(?i)\bDFM\s+ANALYZE\b",s))
        self.assertEqual(selected,DECKS["DFM ANALYZE"])
        self.assertEqual(len(blocks),5)
        def call(s,*args):
            return subprocess.run([os.environ["SVRF_NATIVE_EXE"],"--strict",*args,"-"],input=s.encode(),
                                  capture_output=True,check=True,timeout=20).stdout
        for i in selected:
            with self.subTest(block=i):
                s=blocks[i-1]
                h=re.search(r"(?i)\bDFM\s+ANALYZE\s+(\w+)",s)
                formula=re.search(r"\[\s*(.*?)\s*\]\s*(<=|>=|<|>)\s*(\w+(?:\.\d+)?)",s,re.S)
                self.assertIsNotNone(h)
                self.assertIsNotNone(formula)
                funcs=list(re.finditer(r"(\w+)\((\w*)\)",formula[1]))
                self.assertIn(len(funcs),(1,2))
                win=re.search(r"(?i)\bWINDOW\s+([\d.]+)",s)
                cell=re.search(r"(?i)\bBY\s+CELL\b",s)
                mask=re.search(r"(?i)\bINSIDE\s+OF\s+LAYER\s+(\w+)\s+(CENTERED\s+([\d.]+))",s)
                prefix="LAYER "+h[1]+" 1\n"
                if mask:
                    prefix+="LAYER "+mask[1]+" 2\n"
                if formula[3][0].isalpha():
                    prefix+="VARIABLE "+formula[3]+" 1\n"
                root=parse(s,strict=True)
                trees,formats=[root.to_dict()], [SvrfPrinter().emit(root)]
                self.assertFalse(validate_svrf(prefix+s,strict=True,follow_includes=False).diagnostics)
                if os.getenv("SVRF_NATIVE_EXE"):
                    trees.append(json.loads(call(s,"--ast","--spans")))
                    formats.append(call(s,"--format").decode())
                    self.assertEqual(json.loads(call(prefix+s,"--validate","--no-includes","--diagnostics")),[])
                for t in trees:
                    op,=t["statements"][0]["body"]
                    layer,=op["operands"]
                    self.assertEqual((op["op"],layer["name"],offsets(layer),op["constraints"]),
                                     ("DFM ANALYZE",h[1].upper(),h.span(1),[]))
                    fields=op["modifiers"]
                    expected=sorted((m.start(),m.end()) for m in (formula,win,cell,mask) if m is not None)
                    self.assertEqual([offsets(f) for f in fields],expected)
                    self.assertEqual(offsets(op),(h.start(),expected[-1][1]))
                    f,=(f for f in fields if f["type"]=="AnalyzeFormula")
                    expr,bound=f["expression"],f["constraints"][0]
                    self.assertEqual((len(f["constraints"]),bound["op"],offsets(bound),offsets(bound["value"])),
                                     (1,formula[2],(formula.start(2),formula.end(3)),formula.span(3)))
                    self.assertEqual(bound["value"].get("name",bound["value"].get("value")),
                                     formula[3].upper() if formula[3][0].isalpha() else float(formula[3]))
                    self.assertEqual(offsets(expr),formula.span(1))
                    if len(funcs)==2:
                        self.assertEqual((expr["type"],expr["op"],formula[1][funcs[0].end():funcs[1].start()].strip()),
                                         ("BinaryOp","/","/"))
                        calls=(expr["left"],expr["right"])
                    else:
                        calls=(expr,)
                    for n,m in zip(calls,funcs,strict=True):
                        start=formula.start(1)
                        self.assertEqual((n["type"],n["name"],offsets(n)),
                                         ("FuncCall",m[1].upper(),(start+m.start(),start+m.end())))
                        self.assertEqual([(a["name"],offsets(a)) for a in n["args"]],
                                         [(m[2].upper(),(start+m.start(2),start+m.end(2)))] if m[2] else [])
                    other={f["kind"]:f["arguments"] for f in fields if f["type"]!="AnalyzeFormula"}
                    if win:
                        x,=other["WINDOW"]; self.assertEqual((x["value"],offsets(x)),(float(win[1]),win.span(1)))
                    if cell:
                        self.assertEqual(other["BY CELL"],[])
                    if mask:
                        layer,size=other["INSIDE OF LAYER"]; x,=size["arguments"]
                        self.assertEqual((layer["name"],offsets(layer),size["kind"],offsets(size),x["value"],offsets(x)),
                                         (mask[1].upper(),mask.span(1),"CENTERED",mask.span(2),float(mask[3]),mask.span(3)))
                for f in formats:
                    self.assertTrue(root.structurally_equal(parse(f,strict=True)))
