"""Compare the worked fill and property examples to fields read from their original text."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest
from decimal import Decimal

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceWrapRead(unittest.TestCase):
    def literal(self,n,m,typ):
        self.assertEqual((n["type"],offsets(n)),(typ,m.span()))
        if typ=="LayerRef":
            self.assertEqual(n["name"],m[0].upper())
        elif typ=="StringLiteral":
            self.assertEqual(n["value"],m[0].strip('"'))
        elif typ=="NumberLiteral":
            self.assertEqual(Decimal(str(n["value"])),Decimal(m[0]))
        else:
            self.assertEqual((n["kind"],n["arguments"]),({"H":"HORIZONTAL","V":"VERTICAL"}.get(m[0].upper(),m[0].upper()),[]))

    def check_fields(self,src,tree,title):
        tokens=[m for m in re.finditer(r'//[^\r\n]*|"[^"\r\n]*"|[^\s]+',src) if not m[0].startswith("//")]
        h,= [i for i,t in enumerate(tokens[:-1]) if t[0].upper()=="DFM" and tokens[i+1][0].upper()==title.split()[1]]
        result=tokens[h-2][0].upper()
        a,=(n for n in tree["statements"] if n["type"]=="LayerAssignment" and n["name"]==result)
        op=a["expression"]
        self.assertEqual((op["type"],op["op"],op["constraints"]),("DRCOp",title,[]))
        read=title=="DFM READ"
        i=h+2
        self.assertEqual(len(op["operands"]),1 if read else 2)
        for x in op["operands"]:
            self.literal(x,tokens[i],"NumberLiteral" if tokens[i][0].isdigit() else "LayerRef")
            i+=1
        fields=[]
        while i<len(tokens):
            start=i
            k=tokens[i][0].upper()
            if read and k=="PROPERTY":
                kinds=("GeometryOption","NumberLiteral","StringLiteral")
            elif not read and k in {"1D","2D","CONFLICT"}:
                kinds=("GeometryOption",)
            elif not read and k=="RECTLENGTH" and tokens[i+1][0].upper()=="MAX":
                kinds=("GeometryOption",)
            elif not read and k=="ANCHOR_EDGES":
                kinds=("LayerRef","LayerRef")
                if tokens[i+3][0].upper() in {"45_ALSO","45_ONLY"}: kinds+=("GeometryOption",)
            elif not read and k=="BLOCK":
                kinds=("NumberLiteral","LayerRef")
            elif not read and k in {"WIDTH","RECTLENGTH","DISTRIBUTE","ANCHORSPACE","STEP","MINGAP","MINLENGTH"}:
                kinds=("NumberLiteral",)
            elif not read and k=="EXTEND":
                i+=1
                self.assertEqual(tokens[i][0].upper(),"BY")
                k="EXTEND BY"
                kinds=("NumberLiteral",)
            else: break
            field=op["modifiers"][len(fields)]
            self.assertEqual((field["type"],field["kind"],len(field["arguments"])),("GeometryOption",k,len(kinds)))
            for x,typ in zip(field["arguments"],kinds,strict=True):
                i+=1
                self.literal(x,tokens[i],typ)
            self.assertEqual(offsets(field),(tokens[start].start(),tokens[i].end()))
            fields.append(k)
            i+=1
        self.assertEqual(len(fields),len(op["modifiers"]))
        self.assertEqual(offsets(op),(tokens[h].start(),tokens[i-1].end()))
        if i<len(tokens):
            self.assertIn(tokens[i+1][0],("{","="))  # Only a new rule or assignment may remain.
        if read:
            self.assertEqual(fields,["PROPERTY","PROPERTY"])
            self.assertEqual(tree["statements"][-1]["type"],"RuleCheckBlock")
            self.assertIn("DFM RDB",[n.get("op") for n in descendants(tree["statements"][-1])])
        else:
            self.assertTrue({"WIDTH","RECTLENGTH","ANCHORSPACE","STEP"}<=set(fields))
            self.assertEqual(len({"1D","2D","ANCHOR_EDGES"}&set(fields)),1)
        bound = r"(?:<=|>=|<|>)[ \t]*(?:\d+(?:\.\d+)?|\.\d+)"
        for m in re.finditer(r"\bLENGTH[ \t]+(\w+)((?:[ \t]*"+bound+r")+)", src, re.I):
            inner, = (n for n in descendants(tree) if n.get("op")=="LENGTH" and offsets(n)[0]==m.start())
            layer, = inner["operands"]
            self.assertEqual((inner["type"], offsets(inner), layer["name"], offsets(layer)),
                             ("DRCOp", m.span(), m[1].upper(), m.span(1)))
            for c, printed in zip(inner["constraints"], re.finditer(bound, m[2]), strict=True):
                self.assertEqual(offsets(c), (m.start(2)+printed.start(), m.start(2)+printed.end()))
                a,b=offsets(c["value"])
                self.assertEqual((c["op"],float(src[a:b])), (printed[0][:a-offsets(c)[0]].strip(),c["value"]["value"]))
        return tokens[h+2][0]

    def test_worked_fields(self):
        pages={t:bs for t,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if t in {"DFM READ","DFM WRAP"}}
        self.assertEqual({t:len(bs) for t,bs in pages.items()},{"DFM READ":2,"DFM WRAP":5})
        for title,blocks in pages.items():
            for i,src in enumerate(blocks,1):
                with self.subTest(title=title,index=i):
                    t=parse(src,strict=True)
                    anchor=self.check_fields(src,t.to_dict(),title)
                    scoped=(f"LAYER {anchor} 1\n" if title=="DFM WRAP" and i<=2 else "")+src
                    self.assertFalse(validate_svrf(scoped,strict=True,follow_includes=False).diagnostics)
                    outputs=[SvrfPrinter().emit(t)]
                    if exe:=os.getenv("SVRF_NATIVE_EXE"):
                        def run(source,*args):
                            return subprocess.run([exe,"--strict",*args,"-"],input=source.encode(),capture_output=True,
                                                  timeout=20,check=True).stdout
                        self.check_fields(src,json.loads(run(src,"--ast","--spans")),title)
                        self.assertEqual(json.loads(run(scoped,"--validate","--no-includes","--diagnostics")),[])
                        outputs.append(run(src,"--format").decode())
                    for formatted in outputs:
                        self.assertTrue(t.structurally_equal(parse(formatted,strict=True)))
