"""Check table structure against the operands and numeric intervals in the local manual."""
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

_NUM = r"(?:\d+(?:\.\d*)?|\.\d+)"
_GROW = re.compile(r'\b(TARGETAREA|MINWIDTH|SPACE|STEP|ITERATIONS)\s+("[^"]+"|' + _NUM + r")", re.I)
_ROW = re.compile(r"^[ \t]*(SPACE|WIDTH)\b([^\r\n]*)", re.M|re.I)
_TOKEN = re.compile(r"(WIDTH[12])\b|(<=|>=|!=|==|[<>])\s*(" + _NUM + ")", re.I)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class MeasurementTableReferenceTests(unittest.TestCase):
    def check_growth(self, tree, src, match):
        assignment = tree["statements"][-1]
        op = assignment["expression"]
        self.assertEqual((op["op"],assignment["name"]), ("DFM GROW",match[1].upper()))
        layer, = op["operands"]
        self.assertEqual((layer["name"],offsets(layer)), (match[2].upper(),match.span(2)))
        fields = list(_GROW.finditer(src, match.end()))
        self.assertEqual(len(fields), 5)
        self.assertEqual([m["kind"] for m in op["modifiers"]], [h[1].upper() for h in fields])
        for h,m in zip(fields,op["modifiers"]):
            v, = m["arguments"]
            value = ("StringLiteral",h[2][1:-1]) if h[2].startswith('"') else ("NumberLiteral",float(h[2]))
            self.assertEqual((v["type"],v["value"],offsets(v),offsets(m)), (*value,h.span(2),h.span()))

    def check_table(self, tree, src, match, title, *, guarded=False):
        rule, = tree["statements"]
        op, = rule["body"]
        layer, = op["operands"]
        self.assertEqual((op["op"],layer["name"],offsets(layer)), (title,match[1].upper(),match.span(1)))
        clean = re.sub(r"//[^\r\n]*",lambda m:" "*len(m[0]),src)
        rows = list(_ROW.finditer(clean,match.end()))
        expected = [r[1].upper() for r in rows]
        tail = re.search(r"\bRDB\s+(\S+)",clean,re.I)
        self.assertTrue(rows)
        modifiers = op["modifiers"]
        if guarded:
            control = modifiers[-1]
            self.assertEqual((control["type"],control["name"],control["else_body"]), ("IfDef","REPORT_ON",[]))
            self.assertEqual(offsets(control), (src.index("#IFDEF"),src.index("#ENDIF")+6))
            self.assertEqual(offsets(op)[1], offsets(control)[1])
            modifiers = modifiers[:-1]+control["then_body"]
        self.assertEqual([m["kind"] for m in modifiers], expected+(["RDB"] if tail else []))
        for r,n in zip(rows,modifiers):
            fields = []
            for t in _TOKEN.finditer(clean,r.start(2),r.end(2)):
                if t[1]:
                    fields.append((t[1].upper(),t.start(1),[]))
                    continue
                item = (t[2],float(t[3]),t.span(3))
                if fields and isinstance(fields[-1][-1],list):
                    fields[-1][-1].append(item)
                else:
                    fields.append(item)
            def bound(b):
                self.assertEqual(b["type"],"Constraint")
                return b["op"],b["value"]["value"],offsets(b["value"])
            got = [bound(b) if b["type"]=="Constraint" else
                   (b["kind"],offsets(b)[0],[bound(c) for c in b["arguments"]]) for b in n["arguments"]]
            self.assertEqual(got,fields)
            self.assertEqual(offsets(n),(r.start(1),r.start()+len(r[0].rstrip())))
        if tail:
            n = modifiers[-1]
            dest,*options = n["arguments"]
            self.assertEqual((dest["value"],offsets(dest)), (tail[1],tail.span(1)))
            opt = re.compile(r"MAXIMUM\s+ALL|NOEMPTY|BY\s+CELL\s+NOPSEUDO|WINDOW",re.I)
            self.assertEqual([(o["kind"],offsets(o)[0]) for o in options],
                             [(" ".join(h[0].upper().split()),h.start()) for h in opt.finditer(clean,tail.end())])
            for o in options:
                if o["kind"] == "WINDOW":
                    v, = o["values"]
                    self.assertEqual(v["value"],float(src[slice(*offsets(v))]))

    def test_wrapped_reference_reports(self):
        exe = os.environ.get("SVRF_NATIVE_EXE")
        examples = next(bs for t,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if t=="DFM MEASURE")
        count = 0
        for i, original in enumerate(examples,1):
            begin = re.search(r"^[ \t]*RDB\b", original, re.M|re.I)
            if not begin:
                continue
            with self.subTest(example=i):
                a, b = begin.start(), original.rindex("}")
                src = original[:a]+"#IFDEF REPORT_ON\n"+original[a:b].rstrip()+"\n#ENDIF\n"+original[b:]
                h = re.search(r"\bDFM\s+MEASURE\s+(\w+)",src,re.I)
                declared = "LAYER "+h[1]+" 19\n"+src
                p = parse(src,strict=True)
                self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p),strict=True)))
                self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                trees = [p.to_dict()]
                if exe:
                    def run(s,*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=s.encode(),capture_output=True,
                                              check=True,timeout=30).stdout
                    trees.append(json.loads(run(src,"--ast","--spans")))
                    self.assertEqual(json.loads(run(declared,"--validate","--no-includes","--diagnostics")),[])
                    self.assertTrue(p.structurally_equal(parse(run(src,"--format").decode(),strict=True)))
                for tree in trees:
                    self.check_table(tree,src,h,"DFM MEASURE",guarded=True)
                count += 1
        self.assertEqual(count,4)

    def test_source_rows_fields_reports_and_origins(self):
        exe = os.environ.get("SVRF_NATIVE_EXE")
        def native(src,*args):
            q = subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,timeout=30)
            self.assertEqual(q.returncode,0)
            return q.stdout
        count = 0
        for title,blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in {"DFM GROW","DFM MEASURE","TDDRC"}:
                continue
            for index in DECKS[title]:
                with self.subTest(topic=title,example=index):
                    src = blocks[index-1]
                    if title=="DFM GROW":
                        h = re.search(r"(\w+)\s*=\s*DFM\s+GROW\s+(\w+)",src,re.I)
                        # The property-backed example assumes the source layer of the property operation.
                        input_ = re.search(r"=\s*DFM\s+PROPERTY\s+(\w+)",src,re.I)
                        prefix = "LAYER "+input_[1]+" 19\n" if input_ else ""
                    else:
                        h = re.search(r"\b"+title.replace(" ",r"\s+")+r"\s+(\w+)",src,re.I)
                        prefix = "LAYER "+h[1]+" 19\n"
                    p = parse(src,strict=True)
                    self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p),strict=True)))
                    self.assertFalse(validate_svrf(prefix+src,strict=True,follow_includes=False).diagnostics)
                    trees = [p.to_dict()]
                    if exe:
                        self.assertEqual(json.loads(native(prefix+src,"--validate","--no-includes","--diagnostics")),[])
                        self.assertTrue(p.structurally_equal(parse(native(src,"--format").decode(),strict=True)))
                        trees.append(json.loads(native(src,"--ast","--spans")))
                    for tree in trees:
                        if title=="DFM GROW":
                            self.check_growth(tree,src,h)
                        else:
                            self.check_table(tree,src,h,title)
                    count += 1
        self.assertEqual(count,10)
