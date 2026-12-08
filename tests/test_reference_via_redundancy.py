"""Source-field checks for via declarations and redundant-via operations."""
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


BASE = "DFM REDUNDANT VIAS"
COUNT = BASE+" COUNT"
_OP = re.compile(r"^[ \t]*(\w+)[ \t]*=[ \t]*(DFM[ \t]+(?:NON[ \t]+)?REDUNDANT[ \t]+VIAS(?:[ \t]+COUNT)?)"
                 r'[ \t]+(?:"([^"\n]+)"|(\w+))', re.M | re.I)
_BOUND = re.compile(r"[ \t]*(<=|>=|==|!=|<|>)[ \t]*(\w+)")
_REPORT = re.compile(r"[ \t]*(?:\n[ \t]*)?(RDB)[ \t]+([^\s/]+)", re.I)


def assignments(src):
    for m in _OP.finditer(src):
        op = " ".join(m[2].upper().split())
        cursor = m.end()
        a,b = m.span(3 if m[3] is not None else 4)
        quoted = m[3] is not None
        token = (src[a:b],a-int(quoted),b+int(quoted))
        args, bounds, fields = [], [], []
        if op==COUNT:
            args.append(("StringLiteral",*token))
            while constraint := _BOUND.match(src,cursor):
                word=constraint[2]
                value=("NumberLiteral",int(word)) if word.isdigit() else ("LayerRef",word.upper())
                bounds.append((constraint[1],constraint.start(1),constraint.end(2),*value,*constraint.span(2)))
                cursor=constraint.end()
            assert bounds
            if report := _REPORT.match(src,cursor):
                fields.append(("RDB",report.start(1),report.end(2),"StringLiteral",report[2],*report.span(2)))
                cursor=report.end()
        else:
            args.append(("LayerRef",token[0].upper(),*token[1:]))
            spec = re.compile(r"[ \t]+(\w+)").match(src,cursor)
            assert spec
            args.append(("StringLiteral",spec[1],*spec.span(1)))
            cursor=spec.end()
        assert not src[cursor:].partition("\n")[0].strip()
        yield (m[1].upper(),op,m.start(2),cursor,args,bounds,fields)


def observation(stmt):
    n=stmt["expression"]
    def atom(v):
        return v["type"],v.get("name",v.get("value")),*offsets(v)
    bounds=[(c["op"],*offsets(c),*atom(c["value"])) for c in n["constraints"]]
    fields=[]
    for f in n["modifiers"]:
        assert f["type"]=="GeometryOption"
        dest,=f["arguments"]
        fields.append((f["kind"],*offsets(f),*atom(dest)))
    return (stmt["name"],n["op"],*offsets(n),list(map(atom,n["operands"])),bounds,fields)


def declared_inputs(src):
    if match := re.search(r"=\s*MERGE\s*\((\w+)\s+OR\s+(\w+)\)",src,re.I):
        connect=re.search(r"^CONNECT\s+(\w+)\s+(\w+)\s+BY",src,re.I|re.M)
        layers=set(match.groups()+connect.groups())
    else:
        stacks=re.findall(r"^\s*CONNECTIVITY\b(.*?)\bEND\s+CONNECTIVITY",src,re.M|re.I|re.S)
        layers=set(re.findall(r"\w+"," ".join(stacks))) - {"_TARGET_", "_TARGET1_", "_TARGET2_", "BY"}
        layers.update(re.findall(r"^\s*TARGET\s+(\w+)",src,re.M|re.I))
    assert layers
    return "".join(f"LAYER {name} {i}\n" for i,name in enumerate(sorted(layers),1))+src


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceViaRedundancy(unittest.TestCase):
    def test_transition_via_declarations(self):
        blocks = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))["DFM TRANSITION"]
        full, = (src for src in blocks if re.search(r"\bVIASHAPE\b",src,re.I))
        start = re.search(r"\bDFM\s+SPEC\s+VIA\b",full,re.I).start()
        stop = re.search(r"^.*?\bDFM\s+TRANSITION\b",full[start:],re.I|re.M).start()
        src = full[start:start+stop].rstrip()
        tree = parse(src,strict=True)
        self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        trees,printed = [tree.to_dict()],[SvrfPrinter().emit(tree)]
        if exe := os.environ.get("SVRF_NATIVE_EXE"):
            def run(*options):
                return subprocess.run([exe,"--strict",*options,"-"],input=src.encode(),
                                      capture_output=True,timeout=30,check=True).stdout
            trees.append(json.loads(run("--ast","--spans")))
            printed.append(run("--format").decode())
            self.assertEqual(json.loads(run("--validate","--diagnostics","--no-includes")),[])
        for t in trees:
            words=iter(re.finditer(r"\S+",src))
            self.assertEqual(len(t["statements"]),3)
            for spec in t["statements"]:
                head=next(words)
                self.assertEqual([w[0].upper() for w in (head,next(words),next(words))],["DFM","SPEC","VIA"])
                self.assertEqual((spec["type"],spec["kind"],spec["name"]),("DfmSpec","VIA",next(words)[0].upper()))
                self.assertEqual(len(spec["body"]),3)
                for clause,key in zip(spec["body"],("VIASHAPE","ENC1","ENC2"),strict=True):
                    h=next(words)
                    self.assertEqual((clause["keywords"],h[0].upper()),([key],key))
                    self.assertIn(len(clause["arguments"]),(1,2))
                    for value in clause["arguments"]:
                        v=next(words)
                        self.assertEqual((value["type"],value["value"],offsets(value)),("NumberLiteral",float(v[0]),v.span()))
                    self.assertEqual(offsets(clause),(h.start(),v.end()))
                self.assertEqual(offsets(spec),(head.start(),v.end()))
            self.assertIsNone(next(words,None))
        for text in printed:
            self.assertTrue(tree.structurally_equal(parse(text,strict=True)))

    def test_complete_selections_bounds_and_destinations(self):
        pages={k:v for k,v in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if k in {BASE,COUNT}}
        total = bounds = reports = 0
        for title, sizes in ((BASE,(5,)),(COUNT,(7,11))):
            self.assertEqual(DECKS[title],tuple(range(1,len(pages[title])+1)))
            for number,(src,size) in enumerate(zip(pages[title],sizes,strict=True),1):
                with self.subTest(title=title,number=number):
                    expected=list(assignments(src))
                    total+=len(expected); bounds+=sum(len(e[-2]) for e in expected); reports+=sum(len(e[-1]) for e in expected)
                    tree=parse(src,strict=True)
                    roots,results=[tree.to_dict()],[SvrfPrinter().emit(tree)]
                    full=declared_inputs(src)
                    self.assertFalse(validate_svrf(full,strict=True,follow_includes=False).diagnostics)
                    if exe:=os.environ.get("SVRF_NATIVE_EXE"):
                        def run(s,*options):
                            return subprocess.run([exe,"--strict",*options,"-"],input=s.encode(),
                                                  capture_output=True,timeout=30,check=True).stdout
                        roots.append(json.loads(run(src,"--ast","--spans")))
                        results.append(run(src,"--format").decode())
                        self.assertEqual(json.loads(run(full,"--validate","--diagnostics","--no-includes")),[])
                    for root in roots:
                        self.assertEqual(len(root["statements"]),size)
                        rows=[observation(s) for s in root["statements"]
                              if "REDUNDANT VIAS" in s.get("expression",{}).get("op","")]
                        self.assertEqual(rows,expected)
                    for text in results:
                        self.assertTrue(tree.structurally_equal(parse(text,strict=True)))
        self.assertEqual((total,bounds,reports),(8,9,2))
