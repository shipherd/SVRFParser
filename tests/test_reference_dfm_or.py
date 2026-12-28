"""Check operation fields and their consumers against a configured local reference."""
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


_ROW = re.compile(r"^[ \t]*(\w+)[ \t]*=[ \t]*(DFM[ \t]+OR)\b([^\r\n/]*)", re.I | re.M)
_FIELDS = {"SUM", "MINIMUM", "MAXIMUM", "AVERAGE", "REPRESENT", "VECTOR", "EDGE", "CLUSTER",
           "FULLMATCH", "STRICT", "ONTO"}
_WORD = re.compile(r"\S+")


def expected(src, row):
    words = list(_WORD.finditer(src, row.start(3), row.end(3)))
    inputs, fields = [], []
    i = 0
    while i < len(words):
        token = words[i]
        key = token.group().upper()
        i += 1
        if key not in _FIELDS:
            inputs.append((key, *token.span()))
            continue
        children = []
        if key == "EDGE" and i < len(words) and words[i].group().upper() in {"BOTH", "CONFLICTS"}:
            children.append((words[i].group().upper(), *words[i].span(), []))
            i += 1
        fields.append((key, token.start(), words[i-1].end(), children))
    return row[1].upper(), row.start(2), words[-1].end(), inputs, fields


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmOr(CrossParserChecks):
    def test_fields_spans_and_output_types(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = next(reference_pages(root, titles={"DFM OR"}))[1]
        counts = (5, 9, 3, 3, 8, 5)
        kinds = ("polygon", "polygon", "edge", "edge", "error", "polygon")
        probes = {"polygon": ("SELECT POLYGONS", "EDGE"), "edge": ("CLUSTER", "EDGE"),
                  "error": ("EDGE", "CLUSTER")}
        total = 0
        for index, (src, count, kind) in enumerate(zip(blocks, counts, kinds, strict=True), 1):
            with self.subTest(block=index):
                rows = [expected(src, match) for match in _ROW.finditer(src)]
                self.assertTrue(rows)
                total += len(rows)
                tree = parse(src, strict=True)
                roots = [tree.to_dict()]
                outputs = [SvrfPrinter().emit(tree)]
                if os.environ.get("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(self.native(src, "--strict", "--ast", "--spans")))
                    outputs.append(self.native(src, "--strict", "--format").decode())
                for text in outputs:
                    self.assertTrue(tree.structurally_equal(parse(text, strict=True)))
                for data in roots:
                    self.assertEqual(len(data["statements"]), count)
                    actual = []
                    for stmt in data["statements"]:
                        op = stmt.get("expression", {})
                        if op.get("op") != "DFM OR":
                            continue
                        self.assertEqual(op["type"], "DRCOp")
                        self.assertFalse(op["constraints"])
                        self.assertTrue(all(n["type"] == "LayerRef" for n in op["operands"]))
                        inputs = [(n["name"], *offsets(n)) for n in op["operands"]]
                        fields = [self.option(f) for f in op["modifiers"]]
                        actual.append((stmt["name"], *offsets(op), inputs, fields))
                    self.assertTrue(actual == rows)

                # Supply only the external layers omitted by the worked block.
                declared = {s.name for s in tree.statements}
                missing = {n.name for n in tree.walk() if isinstance(n, ast.LayerRef)} - declared
                self.assertEqual(not missing, index in {2, 5})
                if not missing:
                    self.check(src)
                prefix = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(missing), 1))
                for name, *_ in rows:
                    probe = prefix + src + "\nSyntheticProbe=DFM COPY " + name + " "
                    good, bad = probes[kind]
                    self.check(probe + good)
                    self.check(probe + bad, "semantic.dfm_copy.layer_kind", name)
        self.assertEqual(total, 7)

    def option(self, node):
        self.assertEqual(node["type"], "GeometryOption")
        return node["kind"], *offsets(node), [self.option(c) for c in node["arguments"]]
