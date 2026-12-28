"""Source-position checks for complete, marked pattern measurement examples."""
import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


OP = "DFM PATTERN MEASURE"
_HEAD = re.compile(r"\bDFM\s+PATTERN\s+MEASURE\b", re.I)
_END = re.compile(r"^[ \t]*(?://|\w+[ \t]*(?:=|\{))", re.M)
_ROW = re.compile(r"^[ \t]*(SEED|AREA_PROP|DENSITY_PROP|VERTEX_CNT|POLYGON_(?:CNT|COUNT)|DIST|"
                  r"(?:INT|EXT|ENC|V2V|C2C|CTR2CTR)_DIST|MIN_(?:INT|EXT|ENC|C2C|CENTER_TO_CENTER)|"
                  r"COMPARE|MIN_VALUE|CLASSIFY_PROPERTY|DUP_COUNT)\b", re.I | re.M)
_LABELS = {"COMPARE", "MIN_VALUE", "DUP_COUNT", "CLASSIFY_PROPERTY"}
_WORD = re.compile(r"\w+")
_BOUND = re.compile(r"(==|[<>]=?)\s*(\d+(?:\.\d+)?)")
_ARGS_END = re.compile(r"\b(?:PROP|HALO|MIN|MAX|NOT_INTERACT|THRESHOLD)\b", re.I)


def operations(src):
    for h in _HEAD.finditer(src):
        stop = _END.search(src, h.end())
        end = len(src[:stop.start() if stop else len(src)].rstrip())
        rows = list(_ROW.finditer(src, h.end(), end))
        inputs = list(_WORD.finditer(src, h.end(), rows[0].start()))
        yield (h.start(), end), inputs, rows


def declared(src, ops):
    # Supply only the referenced inputs, not a layer derived within the example.
    names = set(re.findall(r"(?i)(?:DFM\s+PROPERTY|\bSEED)\s+(\w+)", src))
    for _, inputs, _ in ops:
        names.update(t[0] for t in inputs if t[0].upper() != "BY_POLYGON")
    names.difference_update(re.findall(r"(?im)^[ \t]*(\w+)[ \t]*=", src))
    return "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(names), 1)) + src


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class PatternMeasureReference(CrossParserChecks):
    def check_layers(self, actual, expected):
        self.assertEqual([(a["type"], offsets(a)) for a in actual],
                         [("LayerRef", t.span()) for t in expected])
        self.assertTrue(all(a["name"] == t[0].upper() for a, t in zip(actual, expected)))

    def check_op(self, src, n, span, inputs, rows):
        self.assertEqual((n["type"], offsets(n), n["constraints"]), ("DRCOp", span, []))
        args = n["operands"]
        if inputs[0][0].upper() == "BY_POLYGON":
            mode, = args
            self.assertEqual((mode["kind"], offsets(mode)), ("BY_POLYGON", (inputs[0].start(), inputs[-1].end())))
            args, inputs = mode["arguments"], inputs[1:]
        self.check_layers(args, inputs)
        self.assertEqual([f["kind"] for f in n["modifiers"]], [r[1].upper() for r in rows])
        # A wrapped HALO belongs to the current measurement up to the next row.
        stops = [m.start() for m in rows[1:]] + [span[1]]
        for field, row, stop in zip(n["modifiers"], rows, stops):
            end = len(src[:stop].rstrip())
            self.assertEqual(offsets(field), (row.start(1), end))
            if field["kind"] in _LABELS:
                names = [m for m in _WORD.finditer(src, row.end(), end) if m[0].upper() != "OUTPUT_PROP"]
                self.assertEqual([offsets(x) for x in descendants(field) if x["type"] == "DfmPropertyLabel"],
                                 [m.span() for m in names])
            else:
                option = _ARGS_END.search(src, row.end(), end)
                layers = list(_WORD.finditer(src, row.end(), option.start() if option else end))
                self.check_layers([a for a in field["arguments"] if a["type"] == "LayerRef"], layers)
        for v in descendants(n):
            if v["type"] == "DfmPropertyLabel":
                self.assertTrue(v["name"] == src[slice(*offsets(v))])
        self.assertEqual([(c["op"], c["value"]["value"], offsets(c["value"])) for c in descendants(n)
                          if c["type"] == "Constraint"],
                         [(m[1], float(m[2]), m.span(2)) for m in _BOUND.finditer(src, *span)])

    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={OP})
        self.assertEqual(len(blocks), 6)
        for index, (src, count) in enumerate(zip(blocks, (1, 1, 1, 1, 1, 2), strict=True), 1):
            with self.subTest(index=index):
                ops = list(operations(src))
                self.assertEqual(len(ops), count)
                _, trees = self.trees(src)
                for tree in trees:
                    found = [n for n in descendants(tree) if n.get("op") == OP]
                    self.assertEqual(len(found), count)
                    for node, expected in zip(found, ops):
                        self.check_op(src, node, *expected)
                self.check(declared(src, ops))
