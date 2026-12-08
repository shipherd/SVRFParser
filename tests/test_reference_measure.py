"""Source-anchored checks for edge and center measurements in the installed reference."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages

_NUMBER = r"(?<![\w.])(?:\d+\.\d*|\.\d+|\d+)(?![\w.])"
_BOUND = re.compile(r"(<=|>=|==|!=|<|>)[ \t]*(" + _NUMBER + ")")
_ANGLE = re.compile(r"\b(?:(NOT)[ \t]+)?(ANGLE)[ \t]+(\w+)[ \t]+(?=[<>!=])", re.I)
_COG = re.compile(r"\bDFM\s+COG\s+(\w+)\s+(?:(ELLIPSEDEN|RECTDEN)\s+)?", re.I)
_ALIGN = re.compile(r"\bDFM\s+ALIGN\s+(\w+)\s+(\w+)\s+(HORIZONTAL|VERTICAL)\b", re.I)
_ALIGN_FIELD = re.compile(r"\b((?:INSIDE|OUTSIDE|EXTEND|OVERLAP)\s+BY|MINLENGTH|MAXLENGTH|FILL_(?:IN|OUT|EXT|OVL))"
                          r"\s+(" + _NUMBER + r")|\b(OFFSET_ONLY)\b", re.I)
_CONVEX = re.compile(r"\bCONVEX[ \t]+EDGE[ \t]+(\w+)([^\r\n]*)", re.I)
_ENDPOINT = re.compile(r"\b(?:ANGLE[12]|LENGTH[12]|WITH[ \t]+LENGTH)\b", re.I)
_FIELD = re.compile(r"\b(?:EDGE\s+COUNT|INSIDE\s+OF(?:\s+LAYER)?|WINDOW|STEP|CENTERS(?:\s+MAX)?|ERROR\s+ONLY|RDB)\b", re.I)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class GeometryReferenceTests(unittest.TestCase):
    def check_align(self, tree, src):
        clean = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
        h = _ALIGN.search(clean)
        n, = (v for v in descendants(tree) if v.get("op") == "DFM ALIGN")
        self.assertEqual([(v["type"], v["name"], offsets(v)) for v in n["operands"]],
                         [("LayerRef", h[g].upper(), h.span(g)) for g in (1, 2)])
        self.assertEqual(n["constraints"], [])
        expected = [(h[3].upper(), h.span(3), [])]
        for f in _ALIGN_FIELD.finditer(clean, h.end()):
            expected.append((" ".join((f[1] or f[3]).upper().split()), f.span(),
                             [(float(f[2]), f.span(2))] if f[2] else []))
        self.assertEqual([(m["kind"], offsets(m), [(v["value"], offsets(v)) for v in m["arguments"]])
                          for m in n["modifiers"]], expected)
        self.assertEqual(offsets(n), (h.start(), expected[-1][1][1]))

    def check_angles(self, tree, src):
        nodes = list(descendants(tree))
        angles = {offsets(n["expr"]["operand"])[0]: n for n in nodes
                  if n["type"]=="ConstrainedExpr" and n["expr"].get("op")=="ANGLE"}
        negated = {id(n["operand"]) for n in nodes if n["type"]=="UnaryOp" and n["op"]=="NOT"}
        clean = re.sub(r"//[^\r\n]*|@[^\r\n]*", lambda m: " "*len(m[0]), src)
        hits = list(_ANGLE.finditer(clean))
        self.assertTrue(hits)
        self.assertEqual(set(angles), {m.start(3) for m in hits})
        for m in hits:
            n = angles[m.start(3)]
            layer = n["expr"]["operand"]
            self.assertEqual((id(n) in negated, layer["name"], offsets(layer)), (bool(m[1]), m[3].upper(), m.span(3)))
            end = re.search(r"[\r\n}]", clean[m.end():])
            stop = len(clean) if end is None else m.end()+end.start()
            bounds = [(b[1], float(b[2]), b.span(2)) for b in _BOUND.finditer(clean, m.end(), stop)]
            self.assertEqual([(b["op"], b["value"]["value"], offsets(b["value"])) for b in n["constraints"]], bounds)
            options = [(o[0].upper(), o.span()) for o in re.compile(r"\b(?:OBTUSE|PATH_CENTERLINE ONLY)\b",re.I)
                       .finditer(clean,m.end(),stop)]
            self.assertEqual([(o["kind"], offsets(o)) for o in n["modifiers"]],options)

    def check_cog(self, tree, src):
        assignment, = tree["statements"]
        n = assignment["expression"]
        h = _COG.search(src)
        self.assertEqual(n["op"], "DFM COG")
        layer, = n["operands"]
        self.assertEqual((layer["name"], offsets(layer)), (h[1].upper(), h.span(1)))
        condition, = n["constraints"]
        if h[2]:
            self.assertEqual((condition["kind"],offsets(condition)[0]), (h[2].upper(),h.start(2)))
            condition, = condition["arguments"]
        b = _BOUND.match(src, h.end())
        self.assertEqual((condition["op"], condition["value"]["value"], offsets(condition["value"])), (b[1],float(b[2]),b.span(2)))
        # Ignore the quoted filename when finding option keywords.
        text = re.sub(r'"[^"]*"', lambda m: " "*len(m[0]), src)
        heads = list(_FIELD.finditer(text,b.end()))
        self.assertEqual([(m["kind"],offsets(m)[0]) for m in n["modifiers"]],
                         [(" ".join(h[0].upper().split()),h.start()) for h in heads])
        for i,(h,m) in enumerate(zip(heads,n["modifiers"])):
            stop = heads[i+1].start() if i+1<len(heads) else len(src)
            end = h.end()+len(src[h.end():stop].rstrip())
            self.assertEqual(offsets(m)[1], end)
            args = m.get("values",m.get("arguments"))
            if m["kind"] in {"RDB","INSIDE OF LAYER"}:
                raw = re.search(r'"[^"]+"|\w+',src[h.end():end])
                pos = h.end()+raw.start()
                v, = args
                self.assertEqual(offsets(v), (pos,h.end()+raw.end()))
                self.assertEqual(v.get("name",v.get("value")),raw[0][1:-1] if m["kind"]=="RDB" else raw[0].upper())
            else:
                numbers = [(float(b[0]),b.span()) for b in re.compile(_NUMBER).finditer(src,h.end(),end)]
                self.assertEqual([(v["value"],offsets(v)) for v in args],numbers)

    def check_convex(self, tree, src):
        actual = {offsets(n["operands"][0])[0]: n for n in descendants(tree)
                  if n.get("op") == "CONVEX EDGE"}
        source = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
        matches = list(_CONVEX.finditer(source))
        self.assertTrue(matches)
        self.assertEqual(set(actual), {m.start(1) for m in matches})
        for m in matches:
            n = actual[m.start(1)]
            self.assertEqual([v["name"] for v in n["operands"]], [m[1].upper()])
            fields = list(_ENDPOINT.finditer(source, m.start(2), m.end(2)))
            self.assertEqual([(o["kind"], offsets(o)[0]) for o in n["modifiers"]],
                             [(" ".join(f[0].upper().split()), f.start()) for f in fields])
            positions = [(m.start(2), n["constraints"])] + [(f.end(), o["arguments"])
                                                            for f, o in zip(fields, n["modifiers"])]
            for (start, bounds), stop in zip(positions, [f.start() for f in fields]+[m.end(2)]):
                expected = [(b[1], float(b[2]), b.span(2)) for b in _BOUND.finditer(source, start, stop)]
                self.assertEqual([(b["op"], b["value"]["value"], offsets(b["value"])) for b in bounds], expected)

    def test_whole_source_operations(self):
        checks = {"ANGLE":self.check_angles, "NOT ANGLE":self.check_angles, "DFM COG":self.check_cog,
                  "CONVEX EDGE":self.check_convex, "DFM ALIGN":self.check_align}
        target = {"ANGLE":5,"NOT ANGLE":2,"DFM COG":2,"CONVEX EDGE":5,"DFM ALIGN":1}
        counts = {}
        exe = os.environ.get("SVRF_NATIVE_EXE")
        def native(src,*args):
            p = subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,timeout=30)
            self.assertEqual(p.returncode,0)
            return p.stdout
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in target:
                continue
            counts[title] = len(blocks)
            for i,src in enumerate(blocks,1):
                with self.subTest(topic=title,example=i):
                    p = parse(src,strict=True)
                    self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p),strict=True)))
                    trees = [p.to_dict()]
                    if exe:
                        self.assertTrue(p.structurally_equal(parse(native(src,"--format").decode(),strict=True)))
                        trees.append(json.loads(native(src,"--ast","--spans")))
                    for tree in trees:
                        checks[title](tree,src)
                    if title in {"DFM COG", "DFM ALIGN"}:
                        if title == "DFM ALIGN":
                            layers = [_ANGLE.search(src)[3], _ALIGN.search(src)[1]]
                        else:
                            layers = [_COG.search(src)[1], *re.findall(r"\bINSIDE\s+OF\s+LAYER\s+(\w+)",src,re.I)]
                        declared = "".join(f"LAYER {name} {j}\n" for j,name in enumerate(layers,1))+src
                        self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                        if exe:
                            self.assertEqual(json.loads(native(declared,"--validate","--no-includes","--diagnostics")),[])
        self.assertEqual(counts, target)
