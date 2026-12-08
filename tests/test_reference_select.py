"""Check selection roles against the installed reference, not just another parser."""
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


_HEAD = re.compile(r"\bDFM\s+PROPERTY\s+SELECT\s+SECONDARY\b", re.I)
_SELECT = re.compile(r"\bSELECT\s+(\w+)(?::(EXTENT_EDGE|EXTENT|EDGE))?(?:\s+(NOMULTI)\b)?", re.I)
_PROP = re.compile(r'\[\s*("[^"]*"|[-+\w]+)\s*=\s*(\S(?:.*?\S)?)\s*\]'
                   r'(?:\s*(!)?\s*(==|<=|>=|!=|<|>)\s*([\d.]+))?', re.S)
_DERIVED = re.compile(r"\b(\w+):(EXTENT_EDGE|EXTENT|EDGE)\b", re.I)
_OPTION = {"MULTI", "OVERLAP", "UNMERGED"}


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class SelectReferenceTests(unittest.TestCase):
    def check_source(self, tree, src):
        clean = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
        h = _HEAD.search(clean)
        s = _SELECT.search(clean, h.end())
        stop = clean.find("}", s.end())
        stop = stop if stop >= 0 else len(clean)
        props = list(_PROP.finditer(clean, h.end(), stop))
        args_end = min([s.start(), *[m.start() for m in props]])
        words = list(re.compile(r"\w+").finditer(clean, h.end(), args_end))
        n, = (n for n in descendants(tree) if n.get("op") == "DFM PROPERTY SELECT SECONDARY")
        self.assertEqual([(v["name"], offsets(v)) for v in n["operands"]],
                         [(w[0].upper(), w.span()) for w in words if w[0].upper() not in _OPTION])
        self.assertEqual([(m["kind"], offsets(m)) for m in n["modifiers"] if m["type"] == "GeometryOption"],
                         [(w[0].upper(), w.span()) for w in words if w[0].upper() in _OPTION])
        self.assertFalse(n["constraints"])
        clause = n["modifiers"][-1]
        self.assertEqual((clause["type"], clause["nomulti"]), ("DfmSelectClause", bool(s[3])))
        target = clause["target"]
        base = target["layer"] if s[2] else target
        self.assertEqual((base["name"], offsets(base), target.get("kind")), (s[1].upper(), s.span(1), s[2]))
        end = max(s.end(), max(m.end() for m in props))
        self.assertEqual((offsets(n), offsets(clause)), ((h.start(), end), (s.start(), end)))
        pre = [c for c in n["modifiers"] if c["type"] == "DfmPropertyDefinition"]
        for values, expected in ((pre, [m for m in props if m.start()<s.start()]),
                                 (clause["properties"], [m for m in props if m.start()>s.start()])):
            self.assertEqual(len(values), len(expected))
            for d, m in zip(values, expected):
                self.assertEqual((offsets(d), d["name"]["value"], offsets(d["name"]), offsets(d["expression"])),
                                 (m.span(), m[1].strip('"'), m.span(1), m.span(2)))
                self.assertEqual((d["negated"], d["absolute"], d["tolerance"]), (bool(m[3]), False, None))
                self.assertEqual([(b["op"], b["value"]["value"], offsets(b["value"])) for b in d["constraints"]],
                                 [(m[4], float(m[5]), m.span(5))] if m[4] else [])
                calls = sorted((v["name"], offsets(v)[0]) for v in descendants(d) if v["type"] == "FuncCall")
                self.assertEqual(calls, sorted((f[1].upper(), f.start(1)) for f in
                                 re.compile(r"\b(\w+)\s*\(").finditer(clean, *m.span(2))))
        derived = list(_DERIVED.finditer(clean, h.end(), end))
        self.assertEqual(sorted((offsets(v), v["kind"], offsets(v["layer"])) for v in descendants(n)
                                if v["type"] == "DfmLayerDerivation"),
                         [(m.span(), m[2].upper(), m.span(1)) for m in derived])
        if re.search(r"\bDMACRO\b", clean):
            externals = [re.search(r"\bCMACRO\s+\w+\s+(\w+)", clean, re.I)[1]]
        else:
            assigned = set(re.findall(r"^\s*(\w+)\s*=", clean, re.M))
            externals = sorted(({w[0] for w in words if w[0].upper() not in _OPTION}
                                | set(re.findall(r"=\s*EXT\s+(\w+)", clean, re.I))) - assigned)
        return "".join(f"LAYER {name} {i}\n" for i, name in enumerate(externals, 1)), [m.span() for m in derived], n

    def test_whole_selection_examples(self):
        exe = os.environ.get("SVRF_NATIVE_EXE")
        def native(src, *args, status=0):
            p = subprocess.run([exe, "--strict", *args, "-"], input=src.encode(), capture_output=True, timeout=30)
            self.assertEqual(p.returncode, status)
            return p.stdout
        blocks = next(b for t,b in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
                      if t == "DFM PROPERTY SELECT SECONDARY")
        self.assertEqual(len(blocks), 9)
        for i, src in enumerate(blocks, 1):
            with self.subTest(example=i):
                p = parse(src, strict=True)
                self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p), strict=True)))
                declarations, derived, op = self.check_source(p.to_dict(), src)
                deck = declarations + src
                bad = [("semantic.select.macro_derivation", a+len(declarations), b+len(declarations))
                       for a,b in derived] if i == 9 else []
                if i == 9:
                    self.assertEqual(len(bad), 3)
                ds = validate_svrf(deck, strict=True, follow_includes=False).diagnostics
                self.assertEqual(sorted((d.code, d.start_offset, d.end_offset) for d in ds), bad)
                if exe:
                    self.assertTrue(p.structurally_equal(parse(native(src, "--format").decode(), strict=True)))
                    native_op = self.check_source(json.loads(native(src, "--ast", "--spans")), src)[2]
                    positions = lambda root: sorted((v["type"], offsets(v)) for v in descendants(root))
                    self.assertEqual(positions(native_op), positions(op))
                    ds = json.loads(native(deck, "--validate", "--no-includes", "--diagnostics", status=int(bool(bad))))
                    self.assertEqual(sorted((d["code"], d["start_offset"], d["end_offset"]) for d in ds), bad)
