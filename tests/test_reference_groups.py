"""Compare local group examples to their physical fields, without storing the reference text."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"),"local reference not configured")
class ReferenceGroups(unittest.TestCase):
    def test_group_members_and_negative_block(self):
        blocks = next(bs for t,bs in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if t=="GROUP")
        self.assertEqual(len(blocks),5)
        exe = os.getenv("SVRF_NATIVE_EXE")
        def native(src,*opts):
            return subprocess.run([exe,*opts,"-"],input=src.encode(),capture_output=True,check=True).stdout
        for i in DECKS["GROUP"]:
            src = blocks[i-1]
            rows = list(re.finditer(r"(?im)^\s*(GROUP)[ \t]+([^\r\n]+)",src))
            tree = parse(src,strict=True)
            groups = [n for n in tree.statements if isinstance(n,ast.Group)]
            self.assertEqual(len(groups),len(rows))
            outputs = [SvrfPrinter().emit(tree)]
            if exe:
                ns = [v for v in json.loads(native(src,"--strict","--ast","--spans"))["statements"] if v["type"]=="Group"]
                self.assertEqual(len(ns),len(rows))
                outputs.append(native(src,"--strict","--format").decode())
            for j,(row,g) in enumerate(zip(rows,groups,strict=True)):
                fields = list(re.finditer(r'"[^"]*"|\S+',row[2]))
                want = [(m[0][1:-1] if m[0].startswith('"') else m[0].upper(),
                         row.start(2)+m.start(),row.start(2)+m.end()) for m in fields]
                sites = [g.name_site(),*(g.member_site(k) for k in range(len(g.members)))]
                self.assertEqual([(v,s.start_offset,s.end_offset) for v,s in zip((g.name,*g.members),sites,strict=True)],want)
                self.assertEqual((g.start_offset,g.end_offset),(row.start(1),want[-1][2]))
                if exe:
                    v=ns[j]; pos=v["field_spans"]
                    self.assertEqual([(x,s["start_offset"],s["end_offset"]) for x,s in zip((v["name"],*v["members"]),
                                     (pos["name"],*pos["members"]),strict=True)],want)
            for out in outputs:
                self.assertTrue(tree.structurally_equal(parse(out,strict=True)))
                for row in rows:
                    for item in re.findall(r'"[^"]+"',row[2]):
                        self.assertIn(item,out)
        source = blocks[2]
        implicit, = [m for m in re.finditer(r'(?im)^GROUP[^\r\n]*',source) if m[0].count('"')%2]
        pattern, = re.finditer(r'(?im)^GROUP \w+ ("/\w+\.\*")\s*//',source)
        tree, ds = parse_with_diagnostics(source)
        self.assertFalse(ds)
        self.assertTrue(any(isinstance(n,ast.Group) and n.start_offset>implicit.end() for n in tree.statements))
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        expected = [("semantic.group.pattern_target", *pattern.span(1))]
        diagnostics = validate_svrf(source, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code,d.start_offset,d.end_offset) for d in diagnostics],expected)
        if exe:
            self.assertEqual(json.loads(native(source,"--ast")),tree.to_dict(False))
            result = subprocess.run([exe,"--strict","--validate","--diagnostics","-"],
                                    input=source.encode(),capture_output=True,timeout=25)
            self.assertEqual(result.returncode,1)
            self.assertEqual([(d["code"],d["start_offset"],d["end_offset"]) for d in json.loads(result.stdout)],expected)
