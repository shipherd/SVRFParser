"""Check source fields in local manual examples without redistributing the examples."""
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


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class PolygonWorkedExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])))

    def test_selection_fields(self):
        pages = self.pages
        cases = {"HOLES": ("HOLES","HOLES","HOLES","AREA"), "DONUT": ("DONUT","DONUT"),
                 "NOT AREA": ("NOT AREA",), "VERTEX": ("VERTEX",)}
        self.assertEqual([len(pages[k]) for k in ("AREA","NOT DONUT","PERIMETER")], [0, 0, 0])
        for title, ops in cases.items():
            self.assertEqual(DECKS[title], tuple(range(1, len(ops)+1)))
            for i, (src, op) in enumerate(zip(pages[title], ops, strict=True), 1):
                with self.subTest(topic=title, index=i):
                    self.grade(src, op, postfix=title=="DONUT" and i==1, compound=title=="HOLES" and i==4)

    def grade(self, src, op, *, postfix, compound):
        code = re.sub(r"//[^\r\n]*|@[^\r\n]*", lambda m: " "*len(m[0]), src)
        ident = r"[A-Za-z_]\w*"
        layer = (r"(?P<layer>\(\s*(?P<extent>\(\s*EXTENT\s*\))\s+NOT\s+(?P<name>"+ident+r")\s*\))"
                 if compound else r"(?P<layer>(?P<name>"+ident+r"))")
        primary = r"\s+".join(op.split())
        number = r"\d+(?:\.\d+)?"
        bound = r"(?P<cmp><=|>=|==|!=|<|>)\s*(?P<number>"+number+r")"
        if op=="VERTEX":
            pat = primary+r"(?P<bounds>(?:\s+(?:"+bound+r"))+)\s+"+layer
        else:
            pat = (layer+r"\s+"+primary if postfix else primary+r"\s+"+layer)
            pat += r"(?P<bounds>(?:\s+(?:"+bound+r"))*)"
        m, = re.finditer(r"\b"+pat, code, re.I|re.ASCII)
        names = {m["name"].upper()}
        for a,b in re.findall(r"("+ident+r")\s+INSIDE\s+("+ident+r")",code,re.I):
            names.update((a.upper(),b.upper()))
        names.difference_update(s.upper() for s in re.findall(r"("+ident+r")\s*=", code))
        declared = "".join(f'LAYER "{s}" {i}\n' for i,s in enumerate(sorted(names),1))+src
        tree = parse(src, strict=True)
        trees, printed = [tree.to_dict()], [SvrfPrinter().emit(tree)]
        self.assertFalse(validate_svrf(declared, strict=True, follow_includes=False).diagnostics)
        if exe := os.getenv("SVRF_NATIVE_EXE"):
            def run(s,*args):
                return subprocess.run([exe,"--strict",*args,"-"],input=s.encode(),capture_output=True,
                                      check=True,timeout=20).stdout
            trees.append(json.loads(run(src,"--ast","--spans")))
            printed.append(run(src,"--format").decode())
            self.assertFalse(json.loads(run(declared,"--validate","--no-includes","--diagnostics")))
        for root in trees:
            n, = [v for v in descendants(root) if v.get("op") == op]
            self.assertEqual((n["type"],offsets(n),n["modifiers"]), ("DRCOp",m.span(),[]))
            a, = n["operands"]
            self.assertEqual(offsets(a),m.span("layer"))
            if compound:
                self.assertEqual((a["type"],a["op"],a["left"]["type"],a["left"]["op"],offsets(a["left"])),
                                 ("BinaryOp","NOT","DRCOp","EXTENT",m.span("extent")))
                a = a["right"]
            self.assertEqual((a["type"],a["name"],offsets(a)), ("LayerRef",m["name"].upper(),m.span("name")))
            for c, b in zip(n["constraints"], re.compile(bound).finditer(code,*m.span("bounds")), strict=True):
                v = c["value"]
                self.assertEqual((c["type"],c["op"],offsets(c),v["type"],v["value"],offsets(v)),
                                 ("Constraint",b["cmp"],b.span(),"NumberLiteral",float(b["number"]),b.span("number")))
        for formatted in printed:
            self.assertTrue(tree.structurally_equal(parse(formatted, strict=True)))

    def test_scalar_perimeter_calls_from_context(self):
        call=re.compile(r"\bPERIMETER\s*\(\s*(?P<layer>[A-Z_]\w*)\s*\)",re.I|re.ASCII)
        for topic,owner,count in (("DFM FUNCTION","DfmPropertyDefinition",1),
                                  ("DRC TOLERANCE FACTOR NAR","BracketExpr",3)):
            with self.subTest(topic=topic):
                src, = [s for s in self.pages[topic] if call.search(s)]
                if owner=="BracketExpr":
                    # An ellipsis separates the directive from this actual ratio assignment.
                    start, = re.finditer(r"^[ \t]*\w+\s*=\s*NET\s+AREA\s+RATIO\b",src,re.I|re.M)
                    self.assertIn("...",src[:start.start()])
                    src=src[start.start():]
                tree=parse(src,strict=True)
                roots,formats=[tree.to_dict()],[SvrfPrinter().emit(tree)]
                if exe:=os.getenv("SVRF_NATIVE_EXE"):
                    def run(*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,
                                              check=True,timeout=20).stdout
                    roots.append(json.loads(run("--ast","--spans")))
                    formats.append(run("--format").decode())
                matches=list(call.finditer(src))
                self.assertEqual(len(matches),count)
                for root in roots:
                    nodes=list(descendants(root))
                    self.assertFalse(any(n.get("op")=="PERIMETER" and n["type"]=="DRCOp" for n in nodes))
                    calls={offsets(n):n for parent in nodes if parent.get("type")==owner for n in descendants(parent)
                           if n.get("type")=="FuncCall" and n.get("name")=="PERIMETER"}
                    self.assertEqual(set(calls),{m.span() for m in matches})
                    for m in matches:
                        arg,=calls[m.span()]["args"]
                        self.assertEqual((arg["type"],arg["name"],offsets(arg)),
                                         ("LayerRef",m["layer"].upper(),m.span("layer")))
                for text in formats:
                    self.assertTrue(tree.structurally_equal(parse(text,strict=True)))
