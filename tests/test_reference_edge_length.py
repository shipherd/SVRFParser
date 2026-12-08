"""Check three whole specification examples and two separately labelled figure descriptions."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.reference_tree import offsets
from tests.reference_worked import ExampleBlocks
from tests.test_edge_length import OPS, TOLERANCES


class Words(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, s):
        self.text.append(s)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class EdgeLengthReference(unittest.TestCase):
    def test_independent_fields_by_topic(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))
        pages = {row["title"].upper(): row["href"].replace("\\", "/") for row in dictionary_leaves(toc)}
        for topic in (*OPS, *TOLERANCES):
            with self.subTest(topic=topic):
                raw = (root/pages[topic]).read_text(encoding="utf-8")
                blocks = ExampleBlocks()
                blocks.feed(raw)
                if topic in OPS:
                    self.assertEqual(blocks.blocks, [])
                    prose = Words()
                    prose.feed(raw)
                    example = " ".join(" ".join(prose.text).split()).rsplit("Examples", 1)[-1]
                    m = re.search(r"\b(not )?greater than or equal to ([0-9.]+)\b", example, re.I)
                    self.assertIsNotNone(m)
                    self.assertEqual(bool(m[1]), topic.startswith("NOT "))
                    src = "LAYER Wire 1\nR { Wire "+topic+" >= "+m[2]+" }"
                    expected = m[2]
                else:
                    block, = blocks.blocks
                    src = "".join(block).replace("\xa0", " ")
                    printed = re.fullmatch(r"\s*"+r"\s+".join(topic.split())+r"\s+(\d+(?:\.\d+)?)\s*(?://[^\r\n]*)?\s*", src, re.I)
                    self.assertIsNotNone(printed)
                    expected = printed[1]
                tree = parse(src, strict=True)
                self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)
                trees, formats = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if exe := os.environ.get("SVRF_NATIVE_EXE"):
                    def native(*args):
                        return subprocess.run([exe, "--strict", *args, "-"], input=src.encode(), capture_output=True,
                                              check=True, timeout=20).stdout
                    trees.append(json.loads(native("--ast", "--spans")))
                    formats.append(native("--format").decode())
                    self.assertTrue(json.loads(native("--validate", "--no-includes", "--summary"))["valid"])
                for doc in trees:
                    if topic in OPS:
                        n, = doc["statements"][-1]["body"]
                        c, = n["constraints"]
                        layer, = n["operands"]
                        self.assertEqual((n["op"], layer["name"], c["op"], n["modifiers"]), (topic, "WIRE", ">=", []))
                        self.assertEqual(offsets(c), (src.index(">="), src.rindex(expected)+len(expected)))
                        v = c["value"]
                    else:
                        n, = doc["statements"]
                        self.assertEqual((n["type"], n["keywords"]), ("Directive", topic.split()))
                        v, = n["arguments"]
                    a, b = offsets(v)
                    self.assertEqual((v["type"], v["value"], src[a:b]), ("NumberLiteral", float(expected), expected))
                for formatted in formats:
                    self.assertTrue(tree.structurally_equal(parse(formatted, strict=True)))
