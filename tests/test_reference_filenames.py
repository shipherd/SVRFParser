"""Check rule-file inputs against the local filename specifications, not report or netlist output."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.command_dictionary import FILENAME_DIRECTIVES
from svrf_parser.printer import SvrfPrinter
from svrf_parser.svrf_spec.dictionary_source import _Usage, dictionary_leaves
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages

BLOCKS = {
    "DRC AUTOMAP RESULTS DATABASE": (1,), "LAYER DIRECTORY": (1,), "LAYOUT TEXT FILE": (1,),
    "LVS REPORT": (1,), "PERC CONSTRAINTS PATH": (1,), "PERC LDL PROBE PATH": (2,),
    "PERC PATTERN PATH": (1,3), "PERC REPORT": (1,), "PERC UPF PATH": (1,),
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceFilenames(unittest.TestCase):
    def test_all_single_filename_usage_lines(self):
        root=Path(os.environ["SVRF_MANUAL_ROOT"])
        toc=json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))
        found=set()
        for page in dictionary_leaves(toc):
            title=page["title"].upper()
            reader=_Usage()
            reader.feed((root/page["href"].replace("\\","/")).read_text(encoding="utf-8"))
            lines=[" ".join(" ".join(x for _,x in row).split()) for row in reader.lines if row]
            if len(lines)==1 and re.fullmatch(re.escape(title)+r" (?:file(?:_?name)?|path(?:_?name)?)",lines[0],re.I):
                found.add(title)
        self.assertEqual(found,FILENAME_DIRECTIVES|{"INCLUDE"})  # INCLUDE retains its reader and scope rules.

    def test_source_fields_and_worked_decks(self):
        root=Path(os.environ["SVRF_MANUAL_ROOT"])
        pages=dict(reference_pages(root))
        heads="|".join(t.replace(" ",r"[ \t]+") for t in sorted(FILENAME_DIRECTIVES,key=len,reverse=True))
        row=re.compile(r'^[ \t]*(?P<head>'+heads+r''')[ \t]+(?P<file>"[^"\r\n]*"|'[^'\r\n]*'|[^ \t\r\n"']+)[ \t]*(?://[^\r\n]*)?\r?$''',re.I|re.M)
        count=0
        for title,indices in BLOCKS.items():
            for i in indices:
                with self.subTest(topic=title,block=i):
                    s=pages[title][i-1]
                    expected=[(" ".join(m["head"].upper().split()),m["file"].strip("'\""),m.start("head"),m.end("file"))
                              for m in row.finditer(s)]
                    self.assertIn(title,{r[0] for r in expected})
                    count+=len(expected)
                    t=parse(s,strict=True)
                    nodes=[n for n in t.walk() if isinstance(n,ast.Directive) and " ".join(n.keywords) in FILENAME_DIRECTIVES]
                    self.assertEqual([(" ".join(n.keywords),*n.arguments,n.start_offset,n.end_offset) for n in nodes],expected)
                    self.assertEqual([n.argument_site(0).source_text for n in nodes],[m["file"] for m in row.finditer(s)])
                    def fields(tree):
                        return [(" ".join(n["keywords"]),*n["arguments"],*offsets(n)) for n in descendants(tree)
                                if n["type"]=="Directive" and " ".join(n["keywords"]) in FILENAME_DIRECTIVES]
                    ds=validate_svrf(s,strict=True,follow_includes=False).diagnostics
                    if title == "LAYOUT TEXT FILE":
                        # The example references a text layer but omits its declaration.
                        layer, = t.statements[0].arguments
                        self.assertEqual(t.statements[0].keywords, ["TEXT", "LAYER"])
                        self.assertEqual([(d.code, d.severity, d.start_offset, d.end_offset) for d in ds],
                                         [("semantic.reference.undefined", "error", layer.start_offset, layer.end_offset)])
                        complete = "LAYER " + layer.source_text + " 1\n" + s
                        self.assertFalse(validate_svrf(complete, strict=True, follow_includes=False).diagnostics)
                    else:
                        self.assertEqual([d.code for d in ds],["validation.support.limited_feature"] if title=="PERC LDL PROBE PATH" else [])
                    formatted=[SvrfPrinter().emit(t)]
                    if exe:=os.environ.get("SVRF_NATIVE_EXE"):
                        def run(*cmd):
                            return subprocess.run([exe,"--strict",*cmd,"-"],input=s.encode(),capture_output=True,timeout=30)
                        self.assertEqual(fields(json.loads(run("--ast","--spans").stdout)),expected)
                        native=json.loads(run("--validate","--no-includes","--diagnostics").stdout)
                        self.assertCountEqual([(d.code,d.start_offset,d.end_offset) for d in ds],
                                              [(d["code"],d["start_offset"],d["end_offset"]) for d in native])
                        if title == "LAYOUT TEXT FILE":
                            self.assertEqual(native[0]["severity"], "error")
                            fixed = subprocess.run([exe, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                                   input=complete.encode(), capture_output=True, timeout=30)
                            self.assertEqual((fixed.returncode, json.loads(fixed.stdout)), (0, []))
                        formatted.append(run("--format").stdout.decode())
                    for out in formatted:
                        self.assertTrue(t.structurally_equal(parse(out,strict=True)))
        self.assertEqual(count,13)
