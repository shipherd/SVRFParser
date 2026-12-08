"""Grade width operations in complete local worked blocks, including grouped intervals."""
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages

_NUM = r"(?:\d+(?:\.\d*)?|\.\d+)"
_CMP = r"(?:<=|>=|==|!=|<|>)"
_ONE = _CMP+r"\s*"+_NUM
_BOUND = re.compile(r"(?P<op>"+_CMP+r")\s*(?P<value>"+_NUM+r")")
_SELECT = re.compile(r"(?P<layer>\w+)\s+(?P<op>(?:NOT\s+)?WITH\s+WIDTH)\s*"
                     r"(?P<bounds>"+_ONE+r"(?:\s+"+_ONE+r")?)", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class WidthWorkedExamples(unittest.TestCase):
    def test_complete_blocks(self):
        counts = {}
        for name, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if name not in {"WITH WIDTH", "NOT WITH WIDTH"}:
                continue
            counts[name] = []
            for src in blocks:
                clean = re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), src)
                matches = list(_SELECT.finditer(clean))
                counts[name].append(len(matches))
                inputs = {m["layer"] for m in matches}
                inputs.update(re.findall(r"(?im)^[ \t]*ENC[ \t]+(\w+)", clean))
                defs = "".join(f"LAYER {ref} {i}\n" for i, ref in enumerate(sorted(inputs), 1))
                declared = defs+src
                defined, expected = set(), []
                for row in re.finditer(r"(?im)^[ \t]*(?P<stmt>(?P<lhs>\w+)[ \t]*=[^\r\n]*?\S)[ \t]*$", clean):
                    lhs = row["lhs"].upper()
                    if lhs in defined:
                        expected.append(("semantic.duplicate_layer", len(defs)+row.start("stmt"), len(defs)+row.end("stmt")))
                    defined.add(lhs)
                self.assertEqual(len(expected), int(name == "NOT WITH WIDTH"))
                diagnostics = validate_svrf(declared, strict=True, follow_includes=False).diagnostics
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics], expected)
                tree = parse(src, strict=True)
                trees, prints = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if exe := os.getenv("SVRF_NATIVE_EXE"):
                    def run(*flags):
                        return subprocess.run([exe, "--strict", *flags, "-"], input=src.encode(),
                                              capture_output=True, check=True, timeout=20).stdout
                    trees.append(json.loads(run("--ast", "--spans")))
                    prints.append(run("--format").decode())
                    val = subprocess.run([exe, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                         input=declared.encode(), capture_output=True, timeout=20)
                    self.assertEqual(val.returncode, int(bool(expected)))
                    self.assertEqual([(d["code"], d["start_offset"], d["end_offset"])
                                      for d in json.loads(val.stdout)], expected)
                for root in trees:
                    ops = [n for n in descendants(root) if n.get("op") in {"WITH WIDTH", "NOT WITH WIDTH"}]
                    self.assertEqual(len(ops), len(matches))
                    for n, m in zip(ops, matches):
                        start, stop = m.span()
                        if start and clean[start-1] == "(" and clean[stop:stop+1] == ")":
                            start -= 1
                            stop += 1
                        self.assertEqual((n["type"], n["op"], offsets(n), n["modifiers"]), ("DRCOp", name, (start, stop), []))
                        a, = n["operands"]
                        self.assertEqual((a["type"], a["name"], offsets(a)), ("LayerRef", m["layer"].upper(), m.span("layer")))
                        bs = list(_BOUND.finditer(clean, *m.span("bounds")))
                        for c, b in zip(n["constraints"], bs, strict=True):
                            v = c["value"]
                            self.assertEqual((c["type"], c["op"], offsets(c)), ("Constraint", b["op"], b.span()))
                            self.assertEqual((v["type"], v["value"], offsets(v)), ("NumberLiteral", float(b["value"]), b.span("value")))
                for printed in prints:
                    self.assertTrue(tree.structurally_equal(parse(printed, strict=True)))
        self.assertEqual(counts, {"WITH WIDTH": [1, 1], "NOT WITH WIDTH": [2]})
