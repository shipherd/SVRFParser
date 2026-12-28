"""Compare complete local OFFGRID examples with source-derived fields, not just parser parity."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DIRECT_EXAMPLES, reference_pages


_AXIS = r"(?:\w+\s*\*\s*\d+|\d+\s*-\s*\d+|\(-\d+\)|\d+)"
_HEAD = re.compile(r"\b(OFFGRID)\s+(\w+)\s+("+_AXIS+r")(?:\s+("+_AXIS+r"))?",re.I)
_OPTION = re.compile(r"\s+(?:(INSIDE\s+OF\s+LAYER)\s+(\w+)(?:\s+(ABSOLUTE|RELATIVE))?|"
                     r"(OFFSET)\s+(INSIDE\s+BY|OUTSIDE\s+BY)\s+(\d+)|(CENTERS|HINT))",re.I)


def source_axis(text, start):
    end = start+len(text)
    m = re.fullmatch(r"(\w+)\s*([*-])\s*(\d+)",text)
    if not m:
        return "NumberLiteral",(start,end),int(text.strip("()"))
    lhs = ("NumberLiteral",int(m[1])) if m[1].isdecimal() else ("LayerRef",m[1].upper())
    return ("BinaryOp",(start,end),m[2],(lhs[0],(start+m.start(1),start+m.end(1)),lhs[1]),
            ("NumberLiteral",(start+m.start(3),start+m.end(3)),int(m[3])))


def expected(code):
    for m in _HEAD.finditer(code):
        args = [("LayerRef",m.span(2),m[2].upper()),source_axis(m[3],m.start(3))]
        if m[4]:
            args.append(source_axis(m[4],m.start(4)))
        pos, fields = m.end(), []
        while f := _OPTION.match(code,pos):
            if f[1]:
                vals = [("LayerRef",f.span(2),f[2].upper())]
                if f[3]:
                    vals.append(("GeometryOption",f.span(3),f[3].upper(),()))
                field = "GeometryOption",(f.start(1),f.end()),"INSIDE OF LAYER",tuple(vals)
            elif f[4]:
                direction = ("GeometryOption",(f.start(5),f.end())," ".join(f[5].upper().split()),
                             (source_axis(f[6],f.start(6)),))
                field = "GeometryOption",(f.start(4),f.end()),"OFFSET",(direction,)
            else:
                field = "GeometryOption",f.span(7),f[7].upper(),()
            fields.append(field)
            pos = f.end()
        assert code[pos:].partition("\n")[0].strip() in {"","}"}
        yield "OFFGRID",(m.start(1),pos),tuple(args),tuple(fields)


def observe(n):
    k,site = n["type"],offsets(n)
    if k == "DRCOp":
        assert not n["constraints"]
        return n["op"],site,tuple(map(observe,n["operands"])),tuple(map(observe,n["modifiers"]))
    if k == "GeometryOption":
        return k,site,n["kind"],tuple(map(observe,n["arguments"]))
    if k == "BinaryOp":
        return k,site,n["op"],observe(n["left"]),observe(n["right"])
    return k,site,n.get("name",n.get("value"))


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceOffgrid(unittest.TestCase):
    def test_whole_grid_examples(self):
        pages = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
        blocks = next(bs for t,bs in pages if t=="OFFGRID")
        indices = DIRECT_EXAMPLES["OFFGRID"]
        self.assertEqual(indices,tuple(i for i,s in enumerate(blocks,1) if _HEAD.search(s)))
        self.assertNotRegex(blocks[4],r"(?i)\bOFFGRID\b")
        for i, roots_expected, op_count in zip(indices,(1,1,1,1,1,3,8),(1,1,1,2,1,1,2),strict=True):
            with self.subTest(example=i):
                s = blocks[i-1]
                code = re.sub(r"//[^\n]*",lambda m:" "*len(m[0]),s)
                want = list(expected(code))
                self.assertEqual(len(want),op_count)
                names = {(m[1] or m[2]).upper() for m in re.finditer(
                    r"\b(?:OFFGRID|INSIDE\s+OF\s+LAYER|ANGLE|GROW|ENC)\s+(\w+)|=\s*(\w+)\s+CONVEX\s+EDGE",code,re.I)}
                names -= {m[1].upper() for m in re.finditer(r"^\s*(\w+)\s*=",code,re.M)}
                prefix = "".join(f"LAYER {n} {k}\n" for k,n in enumerate(sorted(names),1))
                if i > 5:
                    prefix += blocks[4]+"\n"
                src = prefix+s
                issues = [("semantic.offgrid.resolution","error",*(len(prefix)+x for x in want[0][2][-1][1]))] if i==3 else []
                tree = parse(s,strict=True)
                roots,forms = [tree.to_dict()],[SvrfPrinter().emit(tree)]
                ds = validate_svrf(src,strict=True,follow_includes=False).diagnostics
                self.assertEqual([(d.code,d.severity,d.start_offset,d.end_offset) for d in ds],issues)
                if exe := os.environ.get("SVRF_NATIVE_EXE"):
                    def run(source,*args,status=0):
                        q=subprocess.run([exe,"--strict",*args,"-"],input=source.encode(),capture_output=True,timeout=20)
                        self.assertEqual(q.returncode,status)
                        return q.stdout
                    roots.append(json.loads(run(s,"--ast","--spans"))); forms.append(run(s,"--format").decode())
                    ds=json.loads(run(src,"--validate","--diagnostics","--no-includes",status=int(bool(issues))))
                    self.assertEqual([(d["code"],d["severity"],d["start_offset"],d["end_offset"]) for d in ds],issues)
                for root in roots:
                    self.assertEqual(len(root["statements"]),roots_expected)
                    self.assertEqual([observe(v) for v in descendants(root) if v.get("op")=="OFFGRID"],want)
                for f in forms:
                    self.assertTrue(tree.structurally_equal(parse(f,strict=True)))
