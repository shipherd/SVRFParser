"""Check the copy statements against their original manual rows, without bundling the reference."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import DECKS, reference_pages


_ROW = re.compile(r"^[ \t]*(\w+)[ \t]*=[ \t]*(DFM[ \t]+COPY)[ \t]+([^\n\r/]+)", re.I | re.M)
_MODES = {"REGION", "CENTERLINE", "CLUSTER", "PREMERGE", "CELL", "SELECT"}


def expected(src, m):
    words = list(re.finditer(r"\S+", src[m.start(3):m.end(3)]))
    def span(word):
        return m.start(3) + word.start(), m.start(3) + word.end()
    parts = [w.group().upper() for w in words]
    i = next((i for i,k in enumerate(parts) if k in _MODES), len(parts))
    layers = [(key, *span(w)) for key,w in zip(parts[:i],words[:i])]
    fields = []
    if i < len(parts):
        key, tail = parts[i], parts[i+1:]
        start, end = span(words[i])[0], span(words[-1])[1]
        args = []
        if key == "CELL":
            assert len(tail)==2 and tail[0]=="LIST"
            key = "CELL LIST"
            args.append(("StringLiteral",words[-1].group(),*span(words[-1])))
        elif key == "REGION" and tail:
            assert len(tail)==3 and tail[:2]==["SNAP","BY"]
            args.append(("SNAP BY",span(words[i+1])[0],end,[("NumberLiteral",float(tail[2]),*span(words[-1]))]))
        elif key == "SELECT":
            assert len(tail)==1 and tail[0] in {"POLYGONS","MULTIGONS"}
            args.append((tail[0],*span(words[-1]),[]))
        else:
            assert not tail
        fields.append((key,start,end,args))
    return (m[1].upper(),m.start(2),span(words[-1])[1],layers,fields)


def field(f):
    if f["type"]=="GeometryOption":
        return f["kind"], *offsets(f), [field(v) for v in f["arguments"]]
    return f["type"],f["value"],*offsets(f)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmCopy(CrossParserChecks):
    def test_all_complete_examples(self):
        blocks = next(bs for k,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if k=="DFM COPY")
        self.assertEqual(DECKS["DFM COPY"], tuple(range(1,len(blocks)+1)))
        counts = (2,1,2,2,2,2,2,1,2,2,5,10)
        observed = 0
        for index,(src,count) in enumerate(zip(blocks,counts,strict=True),1):
            with self.subTest(index=index):
                wanted = [expected(src,m) for m in _ROW.finditer(src)]
                self.assertTrue(wanted)
                observed += len(wanted)
                tree = parse(src,strict=True)
                roots, outputs = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if exe := os.environ.get("SVRF_NATIVE_EXE"):
                    def native(*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),
                                              capture_output=True,timeout=30,check=True).stdout
                    roots.append(json.loads(native("--ast","--spans")))
                    outputs.append(native("--format").decode())
                for root in roots:
                    self.assertEqual(len(root["statements"]),count)
                    copies = []
                    for stmt in root["statements"]:
                        n = stmt.get("expression",{})
                        if n.get("op")=="DFM COPY":
                            self.assertEqual(n["constraints"], [])
                            self.assertTrue(all(v["type"]=="LayerRef" for v in n["operands"]))
                            copies.append((stmt["name"],*offsets(n),[(v["name"],*offsets(v)) for v in n["operands"]],
                                           [field(f) for f in n["modifiers"]]))
                    self.assertEqual(copies,wanted)
                for text in outputs:
                    self.assertTrue(tree.structurally_equal(parse(text,strict=True)))
        self.assertEqual(observed,15)

    def test_documented_output_types(self):
        blocks = next(bs for k,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if k=="DFM COPY")
        outputs = ("error", "polygon", "polygon", "edge", "polygon", "polygon",
                   "polygon", "error", "error", "error", "polygon", "polygon")
        modes = {"error": ("EDGE", "CLUSTER"), "edge": ("CLUSTER", "EDGE"),
                 "polygon": ("SELECT POLYGONS", "EDGE")}
        for index, (src, kind) in enumerate(zip(blocks, outputs, strict=True), 1):
            with self.subTest(index=index):
                rows = [expected(src, m) for m in _ROW.finditer(src)]
                names = [name for name, _, _ in rows[0][3]]
                declarations = []
                if index in (1, 3, 4, 9):
                    source = re.search(r"(?im)=[ \t]*(?:EXTERNAL|EXT)[ \t]+(\w+)[ \t]*<", src)
                    self.assertIsNotNone(source)
                    declarations.append("LAYER " + source[1] + " 1")
                elif index == 8:
                    declarations = ["LAYER TestMetal 1", *(n + "=DFM DIRECTION TestMetal UP" for n in names)]
                elif index == 10:
                    declarations = [n + "=DRAWN ACUTE" for n in names]
                elif index not in (11, 12):
                    declarations = [f"LAYER {n} {i}" for i, n in enumerate(names, 1)]
                # The examples without declarations name their external inputs in the accompanying prose.
                deck = "\n".join([*declarations, src, "Probe=DFM COPY " + rows[-1][0] + " "])
                good, bad = modes[kind]
                self.check(deck + good)
                self.check(deck + bad, "semantic.dfm_copy.layer_kind", rows[-1][0])
