"""Independent expectations for the literal source forms in the two text-selection pages."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, reference_pages

_OP = r"(?:NOT[ \t]+)?WITH[ \t]+TEXT"
_ROW = re.compile(r"^[ \t]*\w+[ \t]*=[ \t]*(?:(?P<in>\w+)[ \t]+(?P<post>"+_OP+r")|"
                  r"(?P<pre>"+_OP+r")[ \t]+(?P<layer>\w+))[ \t]+(?P<name>\"[^\"]*\"|\w+)"
                  r"(?:[ \t]+(?P<label>\d+))?(?:[ \t]+(?P<unique>UNIQUE))?"
                  r"(?:\s+(?P<cell>INSIDE\s+OF\s+CELL)\s+(?P<owner>\w+))?[ \t]*\r?$", re.M|re.I)


def expected(src):
    code = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
    local = set(re.findall(r"(?im)^[ \t]*(\w+)[ \t]*=", code))
    inputs = set(re.findall(r"(?im)=[ \t]*NET AREA RATIO[ \t]+(\w+)|=[ \t]*(\w+)[ \t]+AREA\b", code))
    layers = {name for row in inputs for name in row if name}
    ops = []
    for m in _ROW.finditer(code):
        a = "in" if m["in"] else "layer"
        layers.add(m[a])
        name = m["name"]
        args = [("LayerRef", m[a].upper(), m.span(a)),
                ("StringLiteral", name[1:-1], m.span("name")) if name.startswith('"') else ("LayerRef", name, m.span("name"))]
        fields = []
        if m["label"]:
            args.append(("NumberLiteral", int(m["label"]), m.span("label")))
        if m["unique"]:
            fields.append(("UNIQUE", m.span("unique"), []))
        if m["cell"]:
            fields.append(("INSIDE OF CELL", (m.start("cell"), m.end("owner")), [("LayerRef", m["owner"], m.span("owner"))]))
        span = (m.start("in" if m["in"] else "pre"), (fields[-1][1] if fields else args[-1][2])[1])
        ops.append((" ".join((m["pre"] or m["post"]).upper().split()), span, args, [], fields))
    return ops, "".join(f"LAYER {n} {i}\n" for i,n in enumerate(sorted(layers-local), 1))+src


def observed(n):
    def value(v):
        return v["type"], v.get("name", v.get("value")), offsets(v)
    fields = []
    for f in n["modifiers"]:
        assert f["type"] == "GeometryOption"
        fields.append((f["kind"], offsets(f), list(map(value, f["arguments"]))))
    return n["op"], offsets(n), list(map(value,n["operands"])), n["constraints"], fields


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceTextSelection(unittest.TestCase):
    def test_whole_examples_fields_ranges_and_roundtrip(self):
        count = models = 0
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in {"WITH TEXT", "NOT WITH TEXT"}:
                continue
            for i in DECKS[title]:
                with self.subTest(topic=title, example=i):
                    s = blocks[i-1]
                    want, declared = expected(s)
                    self.assertTrue(want)
                    tree = parse(s,strict=True)
                    self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                    trees, forms = [tree.to_dict(True)], [SvrfPrinter().emit(tree)]
                    exe = os.environ.get("SVRF_NATIVE_EXE")
                    if exe:
                        def native(src,*args):
                            p = subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,timeout=30)
                            self.assertEqual(p.returncode,0)
                            return p.stdout
                        trees.append(json.loads(native(s,"--ast","--spans")))
                        forms.append(native(s,"--format").decode())
                        self.assertEqual(json.loads(native(declared,"--validate","--diagnostics","--no-includes")), [])
                    for t in trees:
                        ops = [observed(n) for n in descendants(t) if n["type"] == "DRCOp" and n["op"] == title]
                        self.assertTrue(ops == want, "Text filter, input layers, option owner or source range differs")
                    for f in forms:
                        self.assertTrue(tree.structurally_equal(parse(f,strict=True)))
                    models += len(want)
                    count += 1
        self.assertEqual((count, models), (5, 6))
