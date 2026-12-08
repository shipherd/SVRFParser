"""Check fields, nested formula roles and source ranges in the locally supplied examples."""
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
from tests.test_reference_property import _MERGE_HEAD, blank_comments, verify_source

_NAME=r'(?:"[^"\r\n]+"|[-.\w:]+)'
_TEXT=re.compile(r'\bDFM\s+TEXT\s+(?P<input>'+_NAME+r')\s+(?:(?P<primary>PRIMARY\s+ONLY)\s+)?'
                 r'(?P<prop>PROPERTY\s+(?P<mode>STRING|(?:INVALID\s+)?NUMBER)\s+(?P<label>'+_NAME+r'))',re.I)
_TOKEN=re.compile(r'"[^"\r\n]+"|[-.\w:]+|[,()]')


def formula(case,src,site,root):
    # These examples contain nested calls with simple layers, label arguments and integer ordinals.
    tokens=list(_TOKEN.finditer(src,*site))
    case.assertEqual("".join(t[0] for t in tokens),re.sub(r"\s+","",src[slice(*site)]))
    def read(i,node,literal=False):
        t=tokens[i]
        if i+1<len(tokens) and tokens[i+1][0]=="(":
            case.assertEqual((node["type"],node["name"]),("FuncCall",t[0].upper()))
            i+=2
            for k,arg in enumerate(node["args"]):
                if k:
                    case.assertEqual(tokens[i][0],",")
                    i+=1
                i=read(i,arg,t[0].upper() in {"PROPERTY","SPROPERTY"} and k==1)
            case.assertEqual(tokens[i][0],")")
            case.assertEqual(offsets(node),(t.start(),tokens[i].end()))
        else:
            kind="StringLiteral" if literal else "NumberLiteral" if t[0].isdigit() else "LayerRef"
            value=t[0].strip('"') if literal else int(t[0]) if t[0].isdigit() else t[0].upper()
            case.assertEqual((node["type"],node.get("value",node.get("name")),offsets(node)),(kind,value,t.span()))
        return i+1
    case.assertEqual(read(0,root),len(tokens))


def inspect(case,src,tree):
    blank=blank_comments(src)
    ops={offsets(n)[0]:n for n in descendants(tree) if n.get("op")=="DFM TEXT"}
    found=list(_TEXT.finditer(blank))
    case.assertEqual(set(ops),{m.start() for m in found})
    for m in found:
        op=ops[m.start()]
        layer,=op["operands"]
        case.assertEqual((layer["type"],layer["name"],offsets(layer)),("LayerRef",m["input"].upper(),m.span("input")))
        case.assertEqual((offsets(op),op["constraints"]),(m.span(),[]))
        fields=iter(op["modifiers"])
        if m["primary"]:
            p=next(fields)
            case.assertEqual((p["kind"],p["arguments"],offsets(p)),("PRIMARY ONLY",[],m.span("primary")))
        f=next(fields)
        case.assertEqual((list(fields),f["type"],f["kind"],offsets(f)),([],"GeometryOption","PROPERTY",m.span("prop")))
        k,label=f["arguments"]
        case.assertEqual((k["type"],k["kind"],k["arguments"],offsets(k)),
                         ("GeometryOption"," ".join(m["mode"].upper().split()),[],m.span("mode")))
        case.assertEqual((label["type"],label["value"],offsets(label)),("StringLiteral",m["label"].strip('"'),m.span("label")))
    return (len(found),*verify_source(case,src,tree,merge=True,check_expression=formula))


def context(src):
    blank=blank_comments(src)
    declarations=re.findall(r'(?im)^\s*(?:LAYER\s+([\w.]+)\b|([\w.]+)\s*=)',blank)
    declared={(original or assigned).upper() for original,assigned in declarations}
    originals={m["input"].upper() for m in _TEXT.finditer(blank)}
    primaries={re.match(r'\s+([\w.]+)',blank[m.end():])[1].upper() for m in _MERGE_HEAD.finditer(blank)}
    external=sorted(originals-declared)
    lines=[f"LAYER {n} {i}" for i,n in enumerate(external,100)]
    for i,n in enumerate(sorted(primaries-declared-originals),200):
        lines.extend((f"LAYER FixtureSeed{i} {i}",f"{n}=DFM COPY FixtureSeed{i} REGION UNMERGED"))
    return "\n".join(lines)+("\n" if lines else "")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceTextMerge(unittest.TestCase):
    def test_complete_blocks(self):
        pages=dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))
        totals=[0,0,0]
        for title,count,standalone in (("DFM TEXT",4,1),("DFM PROPERTY MERGE",2,2)):
            self.assertEqual(len(pages[title]),count)
            for i,src in enumerate(pages[title],1):
                with self.subTest(topic=title,block=i):
                    t=parse(src,strict=True)
                    counts=inspect(self,src,t.to_dict())
                    totals=[a+b for a,b in zip(totals,counts)]
                    output=[SvrfPrinter().emit(t)]
                    ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
                    self.assertEqual({d.code for d in ds},set() if i==standalone else {"semantic.reference.undefined"})
                    prefix=context(src)
                    self.assertEqual(bool(prefix),i!=standalone)
                    if prefix:
                        self.assertFalse(validate_svrf(prefix+src,strict=True,follow_includes=False).diagnostics)
                    if exe:=os.getenv("SVRF_NATIVE_EXE"):
                        def run(*args,text=src):
                            return subprocess.run([exe,"--strict",*args,"-"],input=text.encode(),capture_output=True,timeout=30)
                        other=json.loads(run("--ast","--spans").stdout)
                        self.assertEqual(counts,inspect(self,src,other))
                        other_ds=json.loads(run("--validate","--no-includes","--diagnostics").stdout)
                        self.assertCountEqual([(d.code,d.start_offset,d.end_offset) for d in ds],
                                              [(d["code"],d["start_offset"],d["end_offset"]) for d in other_ds])
                        self.assertEqual(run("--validate","--no-includes","--diagnostics",text=prefix+src).returncode,0)
                        output.append(run("--format").stdout.decode())
                    for text in output:
                        self.assertTrue(t.structurally_equal(parse(text,strict=True)))
        self.assertEqual(totals,[5,8,12])
