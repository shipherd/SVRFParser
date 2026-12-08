"""Read transform ownership and numeric/property roles directly from the local manual."""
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
class ReferenceTransforms(unittest.TestCase):
    def check_op(self, title, src, op):
        if title == "DEANGLE":
            m = re.search(r"(?im)^\w+\s*=\s*(DEANGLE\s+(\w+)\s+([\d.]+)\s+([A-Z \t]+))$", src)
            layer, dev = op["operands"]
            self.assertEqual((offsets(op), layer["name"], offsets(layer)), (m.span(1),m[2].upper(),m.span(2)))
            self.assertEqual((dev["type"],dev["value"],offsets(dev)), ("NumberLiteral",float(m[3]),m.span(3)))
            self.assertEqual(op["modifiers"],m[4].upper().split())
            return
        if title == "EXPAND TEXT":
            m = re.search(r"(?im)^\w+\s*=\s*(EXPAND\s+TEXT\s+(\w+)\s+(\w+)\s+BY\s+([\d.]+))", src)
            text, layer = op["operands"]
            (key,val), = op["modifiers"]
            self.assertEqual((offsets(op),text["name"],offsets(text)), (m.span(1),m[2],m.span(2)))
            self.assertEqual((layer["name"],offsets(layer)), (m[3].upper(),m.span(3)))
            self.assertEqual((key,val["type"],val["value"],offsets(val)), ("BY","NumberLiteral",float(m[4]),m.span(4)))
            return
        if title == "DFM EXPAND EDGE":
            m = re.search(r"(?im)^\w+[ \t]*=[ \t]*(DFM[ \t]+EXPAND[ \t]+EDGE[ \t]+(\w+))([^\r\n]*)",src)
            layer, = op["operands"]
            self.assertEqual((offsets(op),layer["name"],offsets(layer)), ((m.start(1),m.end()),m[2].upper(),m.span(2)))
            fields=re.compile(r'(?i)(OUTSIDE\s+BY|INSIDE\s+BY)\s+("([^"]+)")|(UNMERGED)')
            matches=list(fields.finditer(src,m.start(3),m.end(3)))
            self.assertTrue(matches)
            for f,raw in zip(op["modifiers"],matches,strict=True):
                self.assertEqual((f["kind"],offsets(f)),(" ".join((raw[1] or raw[4]).upper().split()),raw.span()))
                if raw[4]:
                    self.assertEqual(f["arguments"],[])
                else:
                    label, = f["arguments"]
                    self.assertEqual((label["type"],label["name"],offsets(label)),("DfmPropertyLabel",raw[3],raw.span(2)))
            return
        if title == "DFM SHIFT EDGE":
            m = re.search(r"(?im)^\w+\s*=\s*(DFM\s+SHIFT\s+EDGE\s+(\[?)(\w+)(\]?))", src)
            self.assertEqual(bool(m[2]), bool(m[4]))
            input_layer, = op["operands"]
            if m[2]:
                self.assertEqual((input_layer["type"], input_layer["mode"], offsets(input_layer)),
                                 ("EdgeDirectedLayer", "positive", (m.start(2),m.end(4))))
                input_layer = input_layer["layer"]
            self.assertEqual((input_layer["name"], offsets(input_layer)), (m[3].upper(),m.span(3)))
            fs = list(re.finditer(r'(?i)(OUTSIDE\s+BY|INSIDE\s+BY|OFFSET|EXTEND\s+BY)\s+("([^"]+)")',
                                  src[m.end():]))
            self.assertTrue(fs)
            for field, raw in zip(op["modifiers"], fs, strict=True):
                arg, = field["arguments"]
                self.assertEqual((field["kind"],offsets(field)), (" ".join(raw[1].upper().split()),
                                 (m.end()+raw.start(),m.end()+raw.end())))
                self.assertEqual((arg["type"],arg["name"],offsets(arg)), ("DfmPropertyLabel",raw[3],
                                 (m.end()+raw.start(2),m.end()+raw.end(2))))
            self.assertEqual(offsets(op), (m.start(1),m.end()+fs[-1].end()))
            return
        m = re.search(r"(?i)\b(ROTATE|SNAP)\s+(\w+)\s+(?:BY\s+)?(\d+)(?:[ \t]+(\(?)-(\d+)\)?)?", src)
        self.assertEqual(offsets(op), m.span())
        layer,*args = op["operands"]
        self.assertEqual((layer["name"], offsets(layer)), (m[2].upper(), m.span(2)))
        if title == "ROTATE":
            (key, value), = op["modifiers"]
            self.assertFalse(args)
            self.assertEqual((key,value["value"],offsets(value)), ("BY",int(m[3]),m.span(3)))
        elif not m[5] or m[4]:
            expected = [(int(m[3]), m.span(3))]
            if m[5]:
                expected.append((-int(m[5]), (m.start(4),m.end())))
            self.assertEqual([(a["value"], offsets(a)) for a in args], expected)
        else:
            diff, = args
            self.assertEqual((diff["op"], offsets(diff)), ("-", (m.start(3),m.end())))
            for key, group in (("left",3),("right",5)):
                self.assertEqual((diff[key]["value"],offsets(diff[key])), (int(m[group]),m.span(group)))

    def test_examples(self):
        counts = {}
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in {"ROTATE","SNAP","DEANGLE","DFM SHIFT EDGE","DFM EXPAND EDGE","EXPAND TEXT"}:
                continue
            counts[title] = len(blocks)
            for i, src in enumerate(blocks,1):
                with self.subTest(title=title, index=i):
                    tree=parse(src,strict=True)
                    roots, formatted = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                    if title in {"DFM SHIFT EDGE","DFM EXPAND EDGE"}:
                        original = re.search(r"(?im)^\w+\s*=\s*(\w+)\s+LENGTH\b", src)
                    elif title == "EXPAND TEXT":
                        original = re.search(r"(?i)\bEXPAND\s+TEXT\s+\w+\s+(\w+)\s+BY", src)
                    else:
                        original = re.search(r"(?i)\b(?:ROTATE|SNAP|DEANGLE)\s+(\w+)", src)
                    pre = "LAYER "+original[1]+" 1\n" if original else ""
                    if title=="DFM EXPAND EDGE" and not pre:
                        external = re.search(r"(?i)\bDFM\s+PROPERTY\s+(\w+)\s+(\w+)\s+OVERLAP",src)
                        pre = "LAYER Boundary 1\n"+external[1]+"=ANGLE Boundary == 0\nLAYER "+external[2]+" 2\n"
                    checked=pre+src
                    negative = re.search(r"\(-\d+\)",src) if title=="SNAP" else None
                    expected = [("semantic.drc.geometry_value",len(pre)+negative.start(),len(pre)+negative.end())] if negative else []
                    ds=validate_svrf(checked,strict=True,follow_includes=False).diagnostics
                    self.assertEqual([(d.code,d.start_offset,d.end_offset) for d in ds],expected)
                    if exe:=os.getenv("SVRF_NATIVE_EXE"):
                        def run(text, *args, rc=0):
                            p=subprocess.run([exe,"--strict",*args,"-"],input=text.encode(),capture_output=True,timeout=30)
                            self.assertEqual(p.returncode,rc)
                            return p.stdout
                        roots.append(json.loads(run(src,"--ast","--spans")))
                        formatted.append(run(src,"--format").decode())
                        ds=json.loads(run(checked,"--validate","--no-includes","--diagnostics",rc=int(bool(expected))))
                        self.assertEqual([(d["code"],d["start_offset"],d["end_offset"]) for d in ds],expected)
                    for root in roots:
                        op, = (x for x in descendants(root) if x.get("op")==title)
                        self.check_op(title,src,op)
                    for text in formatted:
                        self.assertTrue(tree.structurally_equal(parse(text,strict=True)))
        self.assertEqual(counts, {"DFM SHIFT EDGE":2,"ROTATE":1,"SNAP":3,"DEANGLE":1,"DFM EXPAND EDGE":2,"EXPAND TEXT":1})
