"""Source locations, roles and field ownership in the three local directional-grid decks."""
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


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDirectionalGrid(unittest.TestCase):
    def test_marked_examples(self):
        blocks = next(bs for title, bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
                      if title == "OFFGRID DIRECTIONAL")
        self.assertEqual(tuple(range(1, len(blocks)+1)), DECKS["OFFGRID DIRECTIONAL"])
        for i, (s, expected_rows) in enumerate(zip(blocks, (1, 1, 2), strict=True), 1):
            with self.subTest(example=i):
                m = re.search(r'(?i)\b(OFFGRID\s+DIRECTIONAL)\s+("[^"]+"|\w+)\s+INSIDE\s+OF\s+LAYER\s+("[^"]+"|\w+)', s)
                self.assertIsNotNone(m)
                tokens = list(re.finditer(r'\S+', s[m.end():s.rindex("}")]))
                fields = [(t[0].upper(), (m.end()+t.start(),m.end()+t.end())) for t in tokens]
                prefix = "".join(f"LAYER {m[j]} {j}\n" for j in (2, 3))
                t = parse(s, strict=True)
                roots, formats = [t.to_dict()], [SvrfPrinter().emit(t)]
                self.assertFalse(validate_svrf(prefix+s, strict=True, follow_includes=False).diagnostics)
                if exe := os.getenv("SVRF_NATIVE_EXE"):
                    def run(src,*args):
                        return subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,
                                              timeout=20,check=True).stdout
                    roots.append(json.loads(run(s,"--ast","--spans")))
                    formats.append(run(s,"--format").decode())
                    self.assertEqual(json.loads(run(prefix+s,"--validate","--no-includes","--diagnostics")),[])
                for root in roots:
                    rule, = root["statements"]
                    op, = rule["body"]
                    self.assertEqual((op["op"],offsets(op),len(op["operands"]),op["constraints"]),
                                     ("OFFGRID DIRECTIONAL",(m.start(1),fields[-1][1][1]),2,[]))
                    for j,x in enumerate(op["operands"],2):
                        quoted = m[j].startswith('"')
                        self.assertEqual((x["type"],x.get("value",x.get("name")),offsets(x)),
                                         ("StringLiteral" if quoted else "LayerRef", m[j][1:-1] if quoted else m[j].upper(),m.span(j)))
                    pos = count = 0
                    for row in op["modifiers"]:
                        word,site = fields[pos]; pos += 1
                        self.assertEqual((row["type"],row["kind"],offsets(row)[0]),("GeometryOption",word,site[0]))
                        args = row["arguments"]
                        if word == "EDGE":
                            self.assertEqual(args,[])
                        else:
                            self.assertIn(word,{"LEFT","RIGHT","TOP","BOTTOM"}); count += 1
                            for arg in args[:2]:
                                raw,site = fields[pos]; pos += 1
                                self.assertEqual((arg["type"],arg["value"],offsets(arg)),("NumberLiteral",float(raw),site))
                            if pos < len(fields) and fields[pos][0] in {"FACE","NOFACE"}:
                                raw,site = fields[pos]; pos += 1
                                self.assertEqual((len(args),args[2]["kind"],args[2]["arguments"],offsets(args[2])),(3,raw,[],site))
                            else:
                                self.assertEqual(len(args),2)
                        self.assertEqual(offsets(row)[1],site[1])
                    self.assertEqual((count,pos),(expected_rows,len(fields)))
                for f in formats:
                    self.assertTrue(t.structurally_equal(parse(f,strict=True)))
