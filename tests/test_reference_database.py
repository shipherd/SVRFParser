"""Check literal fields and their offsets directly against each local database example."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import offsets
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDatabase(unittest.TestCase):
    def test_complete_database_statements(self):
        title = "DFM DATABASE"
        pages = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
        blocks = next(bs for t, bs in pages if t == title)
        self.assertEqual(DECKS[title], tuple(range(1,len(blocks)+1)))
        for index, src in enumerate(blocks,1):
            with self.subTest(example=index):
                code = re.sub(r"(?m)^[ \t]*//[^\r\n]*", lambda m: " "*len(m[0]), src)
                h = re.search(r'\b(DFM\s+DATABASE)\s+(?:(DIRECTORY)\s+)?("([^"]*)")\s+(OVERWRITE)(?:\s+(REVISIONS))?', code, re.I)
                self.assertIsNotNone(h)
                pos = h.end()
                expected = []
                if h[2]:
                    expected.append("DIRECTORY")
                expected.extend([("StringLiteral",h.span(3),h[4]),"OVERWRITE"])
                if h[6]:
                    expected.append("REVISIONS")
                if g := re.compile(r"\s*(\[\s*(\w+(?:\s+\w+)*)\s*\])").match(code,pos):
                    options = []
                    for m in re.finditer(r"\w+",g[2]):
                        options.append((m[0].upper(),(g.start(2)+m.start(),g.start(2)+m.end())))
                    expected.append(("DatabaseSelection",g.span(1),options))
                    pos = g.end()
                pair = re.compile(r'\s*(ANNOTATE\s*\[\s*(\w+)\s*=\s*("([^"]*)")\s*\])',re.I)
                while m := pair.match(code,pos):
                    expected.append(("DatabaseAnnotation",m.span(1),(m[2],m.span(2)),(m[4],m.span(3))))
                    pos = m.end()
                self.assertFalse(code[pos:].strip())
                tree = parse(src,strict=True)
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
                roots, forms = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if exe := os.environ.get("SVRF_NATIVE_EXE"):
                    def run(*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),
                                              capture_output=True,check=True,timeout=15).stdout
                    roots.append(json.loads(run("--ast","--spans"))); forms.append(run("--format").decode())
                    self.assertEqual(json.loads(run("--validate","--diagnostics","--no-includes")),[])
                for root in roots:
                    stmt, = root["statements"]
                    self.assertEqual((stmt["keywords"],offsets(stmt)), (["DFM","DATABASE"],(h.start(1),pos)))
                    fields = []
                    for a in stmt["arguments"]:
                        if isinstance(a,str):
                            fields.append(a)
                        elif a["type"] == "DatabaseSelection":
                            self.assertTrue(all(not o["arguments"] for o in a["options"]))
                            fields.append((a["type"],offsets(a),[(o["kind"],offsets(o)) for o in a["options"]]))
                        elif a["type"] == "DatabaseAnnotation":
                            fields.append((a["type"],offsets(a),*((a[k]["value"],offsets(a[k])) for k in ("name","value"))))
                        else:
                            fields.append((a["type"],offsets(a),a["value"]))
                    self.assertEqual(fields,expected)
                for form in forms:
                    self.assertTrue(tree.structurally_equal(parse(form,strict=True)))
