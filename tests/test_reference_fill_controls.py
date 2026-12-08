"""Independent source values for fill geometry and embedded control programs."""
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, reference_pages


_NUM = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_COORD = re.compile(r"\s+(?P<body>\(\s*(?P<signed>[+-]?"+_NUM+r")\s*\)|(?P<plain>"+_NUM+r"))(?=\s|$)")
_COMMENTS = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
_PRIMITIVE = re.compile(r"(?i)(?<![\w.:?])(POLYFILL|RECTFILL|STRETCHFILL|ARRAYFILL)(?=\s)")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceFillControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        names = {"DFM SPEC FILL", "DFM SPEC FILL SHAPE", "PEX XACT CONTROL", "PEX REDUCE PARALLEL MOS"}
        cls.blocks = {k:v for k,v in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if k in names}

    def trees(self, src):
        t = parse(src,strict=True)
        outputs = [SvrfPrinter().emit(t)]
        trees = [t.to_dict(True)]
        if exe := os.getenv("SVRF_NATIVE_EXE"):
            def native(s,*args):
                return subprocess.run([exe,"--strict",*args,"-"],input=s.encode(),capture_output=True,check=True).stdout
            trees.append(json.loads(native(src,"--ast","--spans")))
            outputs.append(native(src,"--format").decode())
        for out in outputs:
            self.assertTrue(t.structurally_equal(parse(out,strict=True)))
            if exe: self.assertEqual(json.loads(native(out,"--ast")),json.loads(json.dumps(t.to_dict(False))))
        return trees,outputs

    def test_fill_pairs(self):
        for topic in ("DFM SPEC FILL","DFM SPEC FILL SHAPE"):
            for i in DECKS[topic]:
                src=self.blocks[topic][i-1]
                masked=_COMMENTS.sub(lambda m: re.sub(r"[^\r\n]"," ",m[0]),src)
                heads=list(_PRIMITIVE.finditer(masked))
                self.assertTrue(heads)
                trees,_=self.trees(src)
                for tree in trees:
                    nodes=[n for n in descendants(tree) if n["type"]=="DfmClause" and n["keywords"]
                           and n["keywords"][0] in {"POLYFILL","RECTFILL","STRETCHFILL","ARRAYFILL"}]
                    self.assertEqual(len(nodes),len(heads))
                    for m,node in zip(heads,nodes,strict=True):
                        coords=[]
                        end=m.end()
                        while paired:=_COORD.match(masked,end):
                            coords.append((Decimal(paired["signed"] or paired["plain"]),*paired.span("body")))
                            end=paired.end()
                        self.assertEqual((node["keywords"],offsets(node)[0]),([m[1].upper()],m.start(1)))
                        self.assertGreaterEqual(len(coords),4)
                        args=node["arguments"]
                        self.assertEqual([(Decimal(str(n["value"])),*offsets(n)) for n in args[:len(coords)]],coords)
                        if m[1].upper()=="POLYFILL":
                            self.assertEqual((len(args),len(args)%2,offsets(node)[1]),(len(coords),0,end))

    def test_control_programs_and_case_sensitive_filename(self):
        blocks=self.blocks["PEX XACT CONTROL"]
        for i in DECKS["PEX XACT CONTROL"]:
            src=blocks[i-1]
            trees,outputs=self.trees(src)
            for tree in trees:
                stmt,=tree["statements"]
                self.assertEqual(stmt["keywords"],["PEX","XACT","CONTROL"])
                if "[" in src:
                    a,b=src.index("["),src.rindex("]")+1
                    body,=stmt["arguments"]
                    self.assertEqual((body["type"],body["text"],offsets(body)),("OperationClause",src[a:b],(a,b)))
                    for out in outputs:self.assertIn(src[a:b],out)
                else:
                    m=re.search(r"(?i)\bFILE\s+(\S+)\s*$",src)
                    key,path=stmt["arguments"]
                    self.assertEqual((key,path["value"],offsets(path)),("FILE",m[1],m.span(1)))
        # The external-file example is exercised as control text, not counted as a deck.
        self.trees("PEX XACT CONTROL [\n"+blocks[2]+"\n]")

    def test_reduction_property_program(self):
        src=self.blocks["PEX REDUCE PARALLEL MOS"][8]
        body=src[src.index("["):src.rindex("]")+1]
        trees,outputs=self.trees(src)
        for tree in trees:
            stmt,=tree["statements"]
            self.assertEqual(stmt["keywords"],["PEX","REDUCE","PARALLEL","MOS"])
            self.assertEqual(stmt["arguments"][-1],body)
        for out in outputs:self.assertIn(body,out)
