"""Check original PUSH source roles independently of either parser."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import ExampleBlocks, dictionary_leaves


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePush(unittest.TestCase):
    def test_original_source_roles(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))
        page, = (p for p in dictionary_leaves(toc) if p["title"].upper()=="PUSH")
        html = (root/page["href"].replace("\\","/")).read_text(encoding="utf-8")
        pattern = re.compile(r"(\w+)\s*=\s*(PUSH\s+(\w+)\s+(LOCATE\s+(\w+)))\b", re.I)
        def blocks(all_pre):
            h=ExampleBlocks(all_pre=all_pre); h.feed(html); h.close()
            return ["".join(b).replace("\xa0"," ") for b in h.blocks]
        complete, = blocks(False)
        sources = [complete]
        for snippet in blocks(True):
            if snippet != complete:
                m, = pattern.finditer(snippet)
                sources.append(m[0])
        self.assertEqual(len(sources),2)
        for source in sources:
            m, = pattern.finditer(source)
            tree = parse(source,strict=True)
            trees, formats = [tree.to_dict()], [SvrfPrinter().emit(tree)]
            def native(src,*args):
                return subprocess.run([os.environ["SVRF_NATIVE_EXE"],"--strict",*args,"-"],input=src.encode(),
                                      capture_output=True,check=True,timeout=20).stdout
            if os.getenv("SVRF_NATIVE_EXE"):
                trees.append(json.loads(native(source,"--ast","--spans")))
                formats.append(native(source,"--format").decode())
            for t in trees:
                assignment, = (n for n in t["statements"] if n.get("name")==m[1].upper())
                op=assignment["expression"]
                self.assertEqual((assignment["type"],op["type"],op["op"],offsets(op),op["constraints"]),
                                 ("LayerAssignment","DRCOp","PUSH",m.span(2),[]))
                input_layer,=op["operands"]
                option,=op["modifiers"]
                target,=option["arguments"]
                self.assertEqual((option["type"],option["kind"],offsets(option)),("GeometryOption","LOCATE",m.span(4)))
                for node,k in ((input_layer,3),(target,5)):
                    self.assertEqual((node["type"],node["name"],offsets(node)),("LayerRef",m[k].upper(),m.span(k)))
            for formatted in formats:
                self.assertTrue(tree.structurally_equal(parse(formatted,strict=True)))
            if source==complete:
                cell_input, = re.findall(r"\bINSIDE\s+CELL\s+(\w+)",source,re.I)
                scoped = f"LAYER {cell_input} 1\nLAYER {m[3]} 2\n"+source
                self.assertFalse(validate_svrf(scoped,strict=True,follow_includes=False).diagnostics)
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(native(scoped,"--validate","--no-includes","--diagnostics")),[])
