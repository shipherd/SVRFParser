"""Ratios in unmodified complete reference blocks, checked against their source positions."""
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


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceRatioTests(unittest.TestCase):
    def test_complete_ratio_blocks(self):
        titles = {"NET AREA RATIO", "NET AREA RATIO COUPLED", "DRC MAGNIFY NAR"}
        head = re.compile(r"\bNET\s+AREA\s+RATIO\s+(?:(COUPLED)\s+)?"
                          r"((?:\w+[ \t]+)+)([<>]=?|==)\s*([\w.]+)", re.I)
        exe = os.environ.get("SVRF_NATIVE_EXE")
        blocks = ops = 0
        for title, examples in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title not in titles:
                continue
            for i in DECKS[title]:
                with self.subTest(topic=title, index=i):
                    s = examples[i-1]
                    clean = re.sub(r"(?://|@)[^\r\n]*", lambda m: " "*len(m[0]), s)
                    expected = list(head.finditer(clean))
                    self.assertTrue(expected)
                    tree = parse(s, strict=True)
                    samples = [tree.to_dict(True)]
                    self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
                    ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                    self.assertFalse(any(d.code.startswith("semantic.ratio.") for d in ds))
                    if exe:
                        def native(*args):
                            return subprocess.run([exe, "--strict", *args, "-"], input=s.encode(),
                                                  capture_output=True, timeout=30)
                        p = native("--ast", "--spans")
                        self.assertEqual(p.returncode, 0)
                        samples.append(json.loads(p.stdout))
                        p = native("--format")
                        self.assertTrue(p.returncode == 0 and tree.structurally_equal(parse(p.stdout.decode(), strict=True)))
                        findings = json.loads(native("--validate", "--no-includes", "--diagnostics").stdout)
                        self.assertFalse(any(d["code"].startswith("semantic.ratio.") for d in findings))
                    for sample in samples:
                        matches = [n for n in descendants(sample) if n["type"] == "DRCOp" and
                                   n["op"] in {"NET AREA RATIO", "NET AREA RATIO COUPLED"}]
                        self.assertEqual(len(matches), len(expected))
                        for j, (m, op) in enumerate(zip(expected, matches)):
                            self.assertEqual(offsets(op)[0], m.start())
                            self.assertEqual(op["op"], "NET AREA RATIO COUPLED" if m[1] else "NET AREA RATIO")
                            names = [(v[0].upper(), m.start(2)+v.start(), m.start(2)+v.end())
                                     for v in re.finditer(r"\w+", m[2])]
                            self.assertTrue([(v["name"], *offsets(v)) for v in op["operands"]] == names)
                            c, = op["constraints"]
                            self.assertEqual((c["op"], offsets(c), offsets(c["value"])),
                                             (m[3], (m.start(3), m.end(4)), m.span(4)))
                            end = expected[j+1].start() if j+1 < len(expected) else len(clean)
                            brackets = list(re.compile(r"\[[^\[\]]+\]").finditer(clean, m.end(4), end))
                            formulas = [f for f in op["modifiers"] if f["type"] == "BracketExpr"]
                            self.assertTrue([offsets(f) for f in formulas] == [v.span() for v in brackets])
                            for f, v in zip(formulas, brackets):
                                calls = [n["name"] for n in descendants(f) if n["type"] == "FuncCall"]
                                self.assertEqual(calls, [n.upper() for n in re.findall(r"(\w+)\s*\(", v[0])])
                            reports = [f["destination"] for f in op["modifiers"] if f["type"] == "RatioReport"]
                            files = list(re.compile(r"\bRDB\s+([\w.]+)", re.I).finditer(clean, m.end(4), end))
                            self.assertTrue([(f["value"], offsets(f)) for f in reports] == [(v[1], v.span(1)) for v in files])
                    blocks += 1
                    ops += len(expected)
        self.assertEqual((blocks, ops), (9, 11))

    def test_accumulated_value_fragment_is_not_a_selected_deck(self):
        title = "NET AREA RATIO ACCUMULATE"
        self.assertNotIn(title, DECKS)
        example, = next(blocks for topic, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])) if topic == title)
        self.assertIn("...", example)
        row, = [line for line in example.splitlines() if re.search(r"\bNET AREA RATIO ACCUMULATE\s", line, re.I)]
        inputs = re.search(r"\bACCUMULATE\s+(\w+)\s+(\w+)\s*>", row, re.I)
        values = list(re.finditer(r"\bVALUE\s*\(\s*(\w+)\s*\)", row, re.I))
        self.assertTrue(inputs and len(values) == 2)
        tree = parse(row, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        samples = [tree.to_dict(True)]
        if exe := os.environ.get("SVRF_NATIVE_EXE"):
            p = subprocess.run([exe, "--strict", "--ast", "--spans", "-"], input=row.encode(), capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 0)
            samples.append(json.loads(p.stdout))
        for sample in samples:
            op, = [n for n in descendants(sample) if n.get("op") == title]
            self.assertTrue([(n["name"], offsets(n)) for n in op["operands"]] ==
                            [(inputs[j].upper(), inputs.span(j)) for j in (1, 2)])
            f, = op["modifiers"]
            self.assertEqual(f["type"], "BracketExpr")
            calls = [n for n in descendants(f) if n["type"] == "FuncCall"]
            self.assertTrue([(n["name"], n["args"][0]["name"], offsets(n["args"][0])) for n in calls] ==
                            [("VALUE", m[1].upper(), m.span(1)) for m in values])
