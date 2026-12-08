"""Compare all fields of complete rectangle examples with the original reference text."""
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

_NUM = r"(?:\d+(?:\.\d*)?|\.\d+)"
_FIELDS = re.compile(r"(?P<cmp>[><!=]=|<|>)\s*(?P<value>"+_NUM+r")|"
                     r"(?P<key>MEASURE\s+EXTENTS|ORTHOGONAL\s+ONLY|FIXED|CENTERLINE|CORNER|BY|ASPECT|ABUT)\b|"
                     r"(?P<n>"+_NUM+r")", re.I)
_TITLES = {"RECTANGLE", "NOT RECTANGLE", "ENCLOSE RECTANGLE", "NOT ENCLOSE RECTANGLE"}


def expected(src, title):
    clean = re.sub(r"/\*.*?\*/|//[^\r\n]*", lambda m: " "*len(m[0]), src, flags=re.S)
    head = re.search(r"\b"+r"\s+".join(title.split())+r"\s+(\w+)", clean, re.I)
    assert head
    inputs = [("LayerRef",head[1].upper(),head.span(1))]
    end = head.end()
    first, options = [], []
    for m in _FIELDS.finditer(clean,end):
        assert not clean[end:m.start()].strip()
        if m["key"]:
            options.append([" ".join(m[0].upper().split()),m.start(),m.end(),[]])
        elif m["cmp"]:
            bound = (m["cmp"],m.span(),("NumberLiteral",float(m["value"]),m.span("value")))
            if options:
                assert options[-1][0] in {"BY","ASPECT","ABUT"}
                options[-1][2] = m.end()
                options[-1][3].append(bound)
            else:
                first.append(bound)
        else:
            value = ("NumberLiteral",float(m["n"]),m.span())
            if options:
                assert options[-1][0] in {"CORNER","CENTERLINE"}
                options[-1][2] = m.end()
                options[-1][3].append(value)
            else:
                assert "ENCLOSE" in title
                inputs.append(value)
        end = m.end()
    assert clean[end:].strip() in ("", "}")
    return head.start(),end,inputs,first,options


def observed(node):
    def value(n):
        if n["type"] == "Constraint":
            return (n["op"],offsets(n),value(n["value"]))
        return (n["type"],n.get("name",n.get("value")),offsets(n))
    return (*offsets(node),list(map(value,node["operands"])),list(map(value,node["constraints"])),
            [[m["kind"],*offsets(m),list(map(value,m["arguments"]))] for m in node["modifiers"]])


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceRectangles(unittest.TestCase):
    def test_original_inputs_constraints_options_and_ranges(self):
        checked = 0
        exe = os.environ.get("SVRF_NATIVE_EXE")
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in _TITLES:
                continue
            for i in DECKS[title]:
                with self.subTest(topic=title,example=i):
                    s = blocks[i-1]
                    want = expected(s,title)
                    declared = "LAYER "+want[2][0][1]+" 1\n"+s
                    self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                    t = parse(s,strict=True)
                    trees, formatted = [t.to_dict(True)], [SvrfPrinter().emit(t)]
                    if exe:
                        def native(src,*args):
                            return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),
                                                  capture_output=True,timeout=30)
                        proc = native(s,"--ast","--spans")
                        self.assertEqual(proc.returncode,0)
                        trees.append(json.loads(proc.stdout))
                        proc = native(s,"--format")
                        self.assertEqual(proc.returncode,0)
                        formatted.append(proc.stdout.decode())
                        proc = native(declared,"--validate","--no-includes","--diagnostics")
                        self.assertTrue(proc.returncode == 0 and json.loads(proc.stdout) == [])
                    for tree in trees:
                        ops = [n for n in descendants(tree) if n["type"]=="DRCOp" and n["op"]==title]
                        self.assertTrue(len(ops)==1 and observed(ops[0])==want,
                                        "Rectangle operation, field values, ownership or source offsets differ")
                    for text in formatted:
                        self.assertTrue(t.structurally_equal(parse(text,strict=True)))
                checked += 1
        self.assertEqual(checked,15)
