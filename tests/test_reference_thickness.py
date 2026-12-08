"""Check both printed thickness examples against the original source, not another parser."""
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


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ThicknessReferenceTests(unittest.TestCase):
    def test_source_fields_branch_owners_and_numeric_operands(self):
        topics = {"PEX THICKNESS EQN", "PEX THICKNESS NOMINAL"}
        seen = set()
        exe = os.environ.get("SVRF_NATIVE_EXE")
        def native(text, *args):
            p = subprocess.run([exe, "--strict", *args, "-"], input=text.encode(), capture_output=True, timeout=30)
            self.assertEqual(p.returncode, 0)
            return p.stdout
        for topic, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if topic not in topics:
                continue
            seen.add(topic)
            with self.subTest(topic=topic):
                src, = blocks
                head = re.match(r"\s*PEX\s+THICKNESS\s+(\w+)\s+(EQN|NOMINAL)\b", src, re.I)
                self.assertIsNotNone(head)
                kind = head[2].upper()
                deck = f"LAYER {head[1]} 1\n" + src
                self.assertFalse(validate_svrf(deck, strict=True, follow_includes=False).diagnostics)
                py = parse(src, strict=True)
                trees = [py.to_dict()]
                self.assertTrue(py.structurally_equal(parse(SvrfPrinter().emit(py), strict=True)))
                if exe:
                    self.assertEqual(json.loads(native(deck, "--validate", "--no-includes", "--diagnostics")), [])
                    self.assertTrue(py.structurally_equal(parse(native(src, "--format").decode(), strict=True)))
                    trees.append(json.loads(native(src, "--ast", "--spans")))
                numbers = re.compile(r"(?<![\w.])(?:\d*\.\d+|\d+)(?:[eE][+-]?\d+)?\b")
                numeric = [(m.span(), float(m[0])) for m in numbers.finditer(src, head.end())]
                for tree in trees:
                    n, = tree["statements"]
                    self.assertEqual((n["type"], n["kind"], n["layer"]["name"], offsets(n["layer"])),
                                     ("PexThickness", kind, head[1].upper(), head.span(1)))
                    self.assertEqual(offsets(n), (head.start(), len(src.rstrip())))
                    nodes = list(descendants(n))
                    self.assertEqual([(offsets(t), t["value"]) for t in nodes if t["type"] == "NumberLiteral"], numeric)
                    if kind == "NOMINAL":
                        self.assertEqual((n["body"], n["value"]["type"]), ([], "NumberLiteral"))
                        continue
                    prop, branch, result = n["body"]
                    self.assertEqual((prop["type"], branch["type"], result["type"]),
                                     ("EquationProperty", "IfExpr", "EquationAssignment"))
                    decl = re.search(r"\bPROPERTY\s+(\w+)", src, re.I)
                    self.assertEqual([(x["name"], offsets(x)) for x in prop["names"]], [(decl[1], decl.span(1))])
                    then, = branch["then_body"]
                    alt, = branch["else_body"]
                    positions = [(m[1], m.span(1)) for m in re.finditer(r"\b(\w+)\s*=(?!=)", src)]
                    self.assertEqual([(s["target"]["name"], offsets(s["target"])) for s in (then, alt, result)], positions)
                    self.assertEqual((branch["condition"]["op"], then["value"]["op"], alt["value"]["type"],
                                      result["value"]["op"], result["value"]["right"]["type"]),
                                     ("<=", "*", "FuncCall", "*", "FuncCall"))
                    calls = [(m.start(1), m[1]) for m in re.finditer(r"\b(\w+)\s*\(", src) if m[1].upper() != "IF"]
                    self.assertEqual([(offsets(t)[0], t["name"]) for t in nodes if t["type"] == "FuncCall"], calls)
        self.assertEqual(seen, topics)
