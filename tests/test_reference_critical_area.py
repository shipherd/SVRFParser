"""Check literal defect models against their original text, independently of either parser."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, ExampleBlocks

TITLE = "DFM CRITICAL AREA"
_ASSIGN = re.compile(r"(?m)^[ \t]*(\w+)[ \t]*=[ \t]*")
_HEAD = re.compile(r"DFM\s+CRITICAL\s+AREA\b", re.I)
_MODES = {"SHORT", "OPENWIRE", "OPENUWIRE", "OPENVIA"}
_KEYS = {"S", "D", "OUTPUT", "EXCLUDE", "REGION", "METRIC", "POLYGONAL"}
_WORD = re.compile(r"[A-Za-z_]\w*|\d+(?:\.\d+)?")


def code_only(source):
    return re.sub(r"//[^\r\n]*", lambda m: " "*len(m[0]), source)


def original(source):
    source = code_only(source)
    assignments = list(_ASSIGN.finditer(source))
    models = []
    for index, assignment in enumerate(assignments):
        head = _HEAD.match(source, assignment.end())
        if not head:
            continue
        stop = assignments[index+1].start() if index+1 < len(assignments) else len(source)
        words = list(_WORD.finditer(source, head.end(), stop))
        # Fail on new example syntax rather than silently ignoring punctuation.
        end = head.end()
        for word in words:
            assert not source[end:word.start()].strip()
            end = word.end()
        assert not source[end:stop].strip()
        first, second, *rest = words
        layer, mode = (second, first) if first[0].upper() in _MODES else (first, second)
        key = mode[0].upper()
        assert key in _MODES
        scalar = lambda w: ("NumberLiteral", float(w[0]), w.span())
        ref = lambda w: ("LayerRef", w[0].upper(), w.span())
        mode_args = []
        if key == "OPENVIA" and rest and rest[0][0].upper() not in _KEYS:
            mode_args = [ref(rest.pop(0))]
        mode_end = mode_args[0][-1][1] if mode_args else mode.end()
        fields = [(key, (mode.start(), mode_end), mode_args)]
        while rest:
            field = rest.pop(0)
            key = field[0].upper()
            if key == "S":
                number = scalar(rest.pop(0))
                mark = rest.pop(0) if rest and rest[0][0].upper() == "OUTPUT" else None
                output = ("OUTPUT", mark.span(), []) if mark else None
                fields.append(("DefectRadius", (field.start(), mark.end() if mark else number[-1][1]), number, output))
                continue
            end = field.end()
            args = []
            if key in {"EXCLUDE", "REGION", "METRIC"}:
                tail = rest.pop(0)
                assert tail[0].upper() == {"EXCLUDE":"EDGE", "REGION":"OCTAGONAL", "METRIC":"SQUARE"}[key]
                key += " "+tail[0].upper()
                end = tail.end()
            if key in {"D", "EXCLUDE EDGE"}:
                value = rest.pop(0)
                args = [scalar(value) if key == "D" else ref(value)]
                end = value.end()
            else:
                assert key in {"REGION OCTAGONAL", "METRIC SQUARE", "POLYGONAL"}
            fields.append((key, (field.start(), end), args))
        models.append(((head.start(), words[-1].end()), [ref(layer)], [], fields))
    return models


def observed(op):
    def value(n):
        return n["type"], n.get("name", n.get("value")), offsets(n)

    def option(n):
        assert n["type"] == "GeometryOption"
        return n["kind"], offsets(n), list(map(value, n["arguments"]))

    def field(n):
        if n["type"] != "DefectRadius":
            return option(n)
        return n["type"], offsets(n), value(n["value"]), option(n["output"]) if n["output"] else None

    return offsets(op), list(map(value, op["operands"])), op["constraints"], list(map(field, op["modifiers"]))


def with_input_layers(source):
    # Other statements in these listings derive layers or establish connectivity.
    code = code_only(source)
    words = {w.upper() for w in re.findall(r"\b[A-Za-z_]\w*", code)}
    defined = {m[1].upper() for m in _ASSIGN.finditer(code)}
    syntax = _MODES | _KEYS | set("DFM CRITICAL AREA EDGE OCTAGONAL SQUARE AND OR NOT ENCLOSE CONNECT BY".split())
    inputs = sorted(words - defined - syntax)
    return "".join(f"LAYER {name} {i}\n" for i, name in enumerate(inputs, 1)) + source


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceCriticalArea(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))
        page = next(p for p in dictionary_leaves(toc) if p["title"].upper() == TITLE)
        html = (root/page["href"].replace("\\","/")).read_text(encoding="utf8")
        def blocks(all_pre):
            reader = ExampleBlocks(all_pre=all_pre)
            reader.feed(html)
            reader.close()
            return ["".join(b).replace("\xa0", " ") for b in reader.blocks]
        cls.marked = blocks(False)
        cls.other = [s for s in blocks(True) if s not in cls.marked and _HEAD.search(code_only(s))]

    def check_deck(self, src):
        expected = original(src)
        tree = parse(src, strict=True)
        trees = [tree.to_dict(True)]
        forms = [SvrfPrinter().emit(tree)]
        deck = with_input_layers(src)
        self.assertFalse(validate_svrf(deck, strict=True, follow_includes=False).diagnostics)
        exe = os.environ.get("SVRF_NATIVE_EXE")
        if exe:
            def native(s, *args):
                p = subprocess.run([exe, "--strict", *args, "-"], input=s.encode(), capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0)
                return p.stdout
            trees.append(json.loads(native(src, "--ast", "--spans")))
            forms.append(native(src, "--format").decode())
            self.assertEqual(json.loads(native(deck, "--validate", "--no-includes", "--diagnostics")), [])
        for t in trees:
            actual = [observed(n) for n in descendants(t) if n["type"] == "DRCOp" and n["op"] == TITLE]
            self.assertTrue(actual == expected, "Defect fields, output ownership or source ranges differ")
        for text in forms:
            self.assertTrue(tree.structurally_equal(parse(text, strict=True)))
        selections = [f[3] for _, _, _, fields in expected for f in fields if f[0] == "DefectRadius"]
        return len(expected), len(selections), sum(x is not None for x in selections)

    def check_listings(self, blocks, counts):
        results = []
        for i, src in enumerate(blocks, 1):
            with self.subTest(listing=i):
                results.append(self.check_deck(src))
        self.assertEqual((len(results), *map(sum, zip(*results))), counts)

    def test_all_models_radii_output_choices_and_source_ranges(self):
        self.assertEqual(tuple(i for i,s in enumerate(self.marked,1) if _HEAD.search(code_only(s))), DECKS[TITLE])
        self.check_listings([self.marked[i-1] for i in DECKS[TITLE]], (9, 24, 60, 19))

    def test_illustrative_listings_outside_marked_examples(self):
        self.check_listings(self.other, (4, 10, 22, 10))
