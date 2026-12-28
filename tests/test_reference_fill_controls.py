"""Independent source values for fill geometry and embedded control programs."""
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, DIRECT_EXAMPLES, FILL_COORDINATE_EXAMPLES, FILL_VARIANT_EXAMPLES, reference_pages


_NUM = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_COORD = re.compile(r"\s+(?P<body>\(\s*(?P<signed>[+-]?"+_NUM+r")\s*\)|(?P<plain>"+_NUM+r"))(?=\s|$)")
_VARIABLE = re.compile(r"\s+([A-Za-z_]\w*)(?=\s|$)")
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
            for i in FILL_COORDINATE_EXAMPLES if topic == "DFM SPEC FILL" else DECKS[topic]:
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
                        while True:
                            if paired:=_COORD.match(masked,end):
                                value=Decimal(paired["signed"] or paired["plain"])
                                coords.append(("NumberLiteral",value,*paired.span("body")))
                            elif m[1].upper()=="RECTFILL" and len(coords)<4 and (paired:=_VARIABLE.match(masked,end)):
                                coords.append(("LayerRef",paired[1].upper(),*paired.span(1)))
                            else:
                                break
                            end=paired.end()
                        self.assertEqual((node["keywords"],offsets(node)[0]),([m[1].upper()],m.start(1)))
                        self.assertGreaterEqual(len(coords),4)
                        args=node["arguments"]
                        if m[1].upper()=="RECTFILL":
                            self.assertEqual(len(coords),4)
                        self.assertEqual([(n["type"], n["name"] if n["type"]=="LayerRef" else Decimal(str(n["value"])),
                                           *offsets(n)) for n in args[:len(coords)]],coords)
                        if m[1].upper()=="POLYFILL":
                            self.assertEqual((len(args),len(args)%2,offsets(node)[1]),(len(coords),0,end))

    def test_fill_variants(self):
        # Named shapes and stripes do not start with a fixed four-coordinate box.
        arities = {
            13: (2,), 14: (2, 2), 15: (2, 1, 1, 1), 16: (2, 1), 19: (1, 1),
            23: (5,), 24: (3,), 25: (5,), 26: (4, 4, 1), 29: (3, 3, 5), 30: (3,), 31: (1,),
        }
        self.assertEqual(tuple(arities), FILL_VARIANT_EXAMPLES)
        for index, counts in arities.items():
            with self.subTest(index=index):
                src = self.blocks["DFM SPEC FILL"][index-1]
                masked = _COMMENTS.sub(lambda m: " " * len(m[0]), src)
                heads = list(re.finditer(r"(?i)\b(STRIPE|RECTFILL|FILLSHAPE)\b", masked))
                self.assertEqual(len(heads), len(counts))
                trees, _ = self.trees(src)
                for tree in trees:
                    nodes = [n for n in descendants(tree) if n["type"] == "DfmClause"
                             and n["keywords"][0] in {"STRIPE", "RECTFILL", "FILLSHAPE"}]
                    for field, match, count in zip(nodes, heads, counts, strict=True):
                        args = field["arguments"]
                        self.assertEqual(field["keywords"], [match[0].upper()])
                        self.assertEqual(len(args), count)
                        self.assertEqual(offsets(field), (match.start(), offsets(args[-1])[1]))

    def test_output_fields(self):
        # OUTPUT introduces coordinates, shape references or tied stack pairs.
        cases = {4: (5,) * 6, 5: (8, 8), 6: (3, 4) * 5 + (3,), 7: (4, 9, 4),
                 9: (2, 2), 10: (2, 2), 11: (2, 2), 27: (3, 5, 4, 3)}
        for index, arities in cases.items():
            with self.subTest(index=index):
                src = self.blocks["DFM SPEC FILL"][index-1]
                masked = _COMMENTS.sub(lambda m: " " * len(m[0]), src)
                heads = list(re.finditer(r"(?i)\bOUTPUT\b", masked))
                self.assertEqual(len(heads), len(arities))
                trees, _ = self.trees(src)
                for tree in trees:
                    nodes = [n for n in descendants(tree) if n["type"] == "DfmClause"
                             and n["keywords"] == ["OUTPUT"]]
                    for node, match, count in zip(nodes, heads, arities, strict=True):
                        args = node["arguments"]
                        self.assertEqual(len(args), count)
                        self.assertEqual(offsets(node), (match.start(), offsets(args[-1])[1]))
                if index in (6, 7, 27):
                    ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
                    self.assertEqual([d.code for d in ds], ["semantic.reference.undefined"] * {6: 2, 7: 3, 27: 0}[index])

    def test_control_programs_and_case_sensitive_filename(self):
        blocks=self.blocks["PEX XACT CONTROL"]
        for i in DIRECT_EXAMPLES["PEX XACT CONTROL"]:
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
