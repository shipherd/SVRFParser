"""Use the printed dimensional fields, not another parser, as expectations."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.reference_tree import descendants, offsets
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDimensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {k: v for k,v in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]))
                     if k in {"SHIFT", "INTERNAL", "EXTERNAL", "ENCLOSURE", "SIZE"}}
        cls.exe = os.environ.get("SVRF_NATIVE_EXE")

    def native(self, s, *args):
        return subprocess.run([self.exe, "--strict", *args, "-"], input=s.encode(),
                              capture_output=True, timeout=30)

    def test_size_operands_options_and_distances_in_all_five_blocks(self):
        num = r"-?(?:\d+(?:\.\d*)?|\.\d+)"
        size = re.compile(r"^\s*\w+\s*=\s*(?P<op>SIZE)\s+(?P<input>\w+)\s+BY\s+"
                          r"(?P<by>"+num+r"|\w+)(?:\s+(?P<mode>OVERUNDER|OVERLAP ONLY|"
                          r"INSIDE OF\s+(?P<layer>\w+)\s+STEP\s+(?P<step>"+num+r")))?\s*$", re.I)
        other = re.compile(r"^\s*(?:\w+\s*=\s*)?(\w+)\s+(?:CUT|OUTSIDE|INTERACT|NOT)\s+(\w+)\s*$",re.I)
        checked = restricted = 0
        for index in DECKS["SIZE"]:
            with self.subTest(example=index):
                s = self.pages["SIZE"][index-1]
                layers, scalars, rows = set(), set(), []
                for line in re.finditer(r"[^\r\n]+",s):
                    raw = line[0].partition("//")[0]
                    if m := size.fullmatch(raw):
                        rows.append((line.start(),m))
                        layers.add(m["input"].upper())
                        if m["layer"]:
                            layers.add(m["layer"].upper())
                        if not re.fullmatch(num,m["by"]):
                            scalars.add(m["by"].upper())
                    elif m := other.fullmatch(raw):
                        layers.update(v.upper() for v in m.groups())
                self.assertEqual(len(rows),(1,1,2,1,2)[index-1])
                tree = parse(s,strict=True)
                trees, outputs = [tree.to_dict()], [SvrfPrinter().emit(tree)]
                if self.exe:
                    r = self.native(s,"--ast","--spans")
                    self.assertEqual(r.returncode,0)
                    trees.append(json.loads(r.stdout))
                    r = self.native(s,"--format")
                    self.assertEqual(r.returncode,0)
                    outputs.append(r.stdout.decode())
                for root in trees:
                    ops = [n for n in descendants(root) if n.get("op")=="SIZE"]
                    self.assertEqual(len(ops),len(rows))
                    for n,(base,m) in zip(ops,rows):
                        def span(key):
                            return base+m.start(key), base+m.end(key)
                        a, = n["operands"]
                        self.assertEqual((a["type"],a["name"],offsets(a)),("LayerRef",m["input"].upper(),span("input")))
                        self.assertEqual(offsets(n),(span("op")[0],span("mode" if m["mode"] else "by")[1]))
                        by,*mods = n["modifiers"]
                        name,val = by
                        self.assertEqual((name,offsets(val)),("BY",span("by")))
                        if re.fullmatch(num,m["by"]):
                            self.assertEqual((val["type"],val["value"]),("NumberLiteral",float(m["by"])))
                        else:
                            self.assertEqual((val["type"],val["name"]),("LayerRef",m["by"].upper()))
                        if not m["mode"]:
                            self.assertEqual(mods,[])
                        elif m["layer"]:
                            r, = mods
                            self.assertEqual((r["type"],r["kind"],offsets(r)),("SizeRestriction","INSIDE OF",span("mode")))
                            self.assertEqual((r["layer"]["name"],offsets(r["layer"])),(m["layer"].upper(),span("layer")))
                            self.assertEqual((r["step"]["value"],offsets(r["step"])),(float(m["step"]),span("step")))
                        elif m["mode"].upper()=="OVERLAP ONLY":
                            flag, = mods
                            self.assertEqual((flag["kind"],flag["arguments"],offsets(flag)),("OVERLAP ONLY",[],span("mode")))
                        else:
                            self.assertEqual(mods,[m["mode"].upper()])
                checked += len(rows)
                restricted += sum(bool(m["layer"]) for _,m in rows)
                for text in outputs:
                    self.assertTrue(tree.structurally_equal(parse(text,strict=True)))
                layers -= {w.upper() for w in re.findall(r"^\s*(\w+)\s*=",s,re.M)}
                declarations = "".join(f"LAYER {w} {i}\n" for i,w in enumerate(sorted(layers),1))
                source = declarations + "".join("VARIABLE "+w+" 1\n" for w in sorted(scalars)) + s
                self.assertFalse(validate_svrf(source,strict=True,follow_includes=False).diagnostics)
                if self.exe:
                    r = self.native(source,"--validate","--diagnostics","--no-includes")
                    self.assertEqual((r.returncode,json.loads(r.stdout)),(0,[]))
        self.assertEqual((checked,restricted),(7,3))

    def test_edge_selection_from_complete_examples(self):
        arg = r"(?:\[\w+\]|\(\w+\)|\w+)"
        check = re.compile(r"^\s*(?:\w+\s*=\s*)?(?P<head>int(?:ernal)?|ext(?:ernal)?|enc(?:losure)?)\s+"
                           r"(?P<a>"+arg+r")(?:\s+(?P<b>"+arg+r"))?\s*(?P<cmp><=?|>=?)\s*"
                           r"(?P<bound>\d+(?:\.\d+)?|\.\d+)(?P<options>(?:\s+ABUT\s*<\s*\d+\s+SINGULAR)?)\s*$", re.I)
        checked, selected = 0, 0
        for title in ("INTERNAL", "EXTERNAL", "ENCLOSURE"):
            for index in DECKS[title]:
                with self.subTest(topic=title, example=index):
                    s = self.pages[title][index-1]
                    matches = [(line.start(), m) for line in re.finditer(r"[^\r\n]+", s)
                               if (m := check.fullmatch(line[0].partition("//")[0]))]
                    self.assertEqual(len(matches), 3 if title=="INTERNAL" else 1)
                    t = parse(s, strict=True)
                    trees = [t.to_dict()]
                    outputs = [SvrfPrinter().emit(t)]
                    if self.exe:
                        proc = self.native(s, "--ast", "--spans")
                        self.assertEqual(proc.returncode, 0)
                        trees.append(json.loads(proc.stdout))
                        proc = self.native(s, "--format")
                        self.assertEqual(proc.returncode, 0)
                        outputs.append(proc.stdout.decode())
                    external = set()
                    for root in trees:
                        ops = [n for n in descendants(root) if n.get("op") in {"INT", "EXT", "ENC"}]
                        self.assertEqual(len(ops), len(matches))
                        for op, (base, m) in zip(ops, matches):
                            self.assertEqual(op["op"], m["head"].upper()[:3])
                            self.assertEqual(offsets(op), (base+m.start("head"), base+m.end("options")))
                            args = [k for k in ("a","b") if m[k]]
                            self.assertEqual(len(args), len(op["operands"]))
                            for key, operand in zip(args, op["operands"]):
                                text = m[key]
                                start, end = base+m.start(key), base+m.end(key)
                                self.assertEqual(offsets(operand), (start, end))
                                if text[0] in "[(":
                                    self.assertEqual((operand["type"], operand["mode"]),
                                                     ("EdgeDirectedLayer", "positive" if text[0]=="[" else "negative"))
                                    if root is trees[0]:
                                        selected += 1
                                    for out in outputs:
                                        self.assertIn(text.upper(), out.upper())
                                    start, end, operand, text = start+1, end-1, operand["layer"], text[1:-1]
                                self.assertEqual((operand["type"], operand["name"], offsets(operand)),
                                                 ("LayerRef", text.upper(), (start, end)))
                                external.add(text.upper())
                            bound, = op["constraints"]
                            self.assertEqual((bound["op"], offsets(bound)),
                                             (m["cmp"], (base+m.start("cmp"), base+m.end("bound"))))
                            self.assertEqual((bound["value"]["value"], offsets(bound["value"])),
                                             (float(m["bound"]), (base+m.start("bound"), base+m.end("bound"))))
                            self.assertEqual(op["modifiers"], re.sub(r"\s*<\s*", "<", m["options"].upper()).split())
                    checked += len(matches)
                    for out in outputs:
                        self.assertTrue(t.structurally_equal(parse(out, strict=True)))
                    for assigned in re.findall(r"^\s*(\w+)\s*=", s, re.M):
                        external.discard(assigned.upper())
                    declared = "".join(f"LAYER {w} {i}\n" for i,w in enumerate(sorted(external),1)) + s
                    self.assertFalse(validate_svrf(declared, strict=True, follow_includes=False).diagnostics)
                    if self.exe:
                        proc = self.native(declared, "--validate", "--diagnostics", "--no-includes")
                        self.assertEqual((proc.returncode, json.loads(proc.stdout)), (0, []))
        self.assertEqual((checked,selected), (6,4))

    def test_do_not_normalize_spaced_comparison_in_reference(self):
        s = self.pages["INTERNAL"][0]
        self.assertRegex(s, r"<\s+=")
        with self.assertRaises(ParseError):
            parse(s, strict=True)
        if self.exe:
            self.assertNotEqual(self.native(s, "--ast").returncode, 0)

    def test_two_axes_and_commented_negative_example(self):
        blocks = self.pages["SHIFT"]
        self.assertEqual(len(blocks), 3)
        num = r"(?:\d+(?:\.\d*)?|\.\d+)"
        axis = r"(\(-" + num + r"\)|" + num + r")"
        syntax = re.compile(r"\s*SHIFT\s+(\w+)\s+(BY)\s+" + axis + r"\s+" + axis + r"\s*", re.I)
        for i in DECKS["SHIFT"]:
            s = blocks[i-1]
            m = syntax.fullmatch(s)
            self.assertIsNotNone(m)
            tree = parse(s, strict=True)
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
            declared = "LAYER " + m[1] + " 1\nOut = " + s
            self.assertFalse(validate_svrf(declared, strict=True, follow_includes=False).diagnostics)
            trees = [tree.to_dict()]
            if self.exe:
                proc = self.native(s, "--ast", "--spans")
                self.assertEqual(proc.returncode, 0)
                trees.append(json.loads(proc.stdout))
                proc = self.native(s, "--format")
                self.assertEqual(proc.returncode, 0)
                self.assertTrue(tree.structurally_equal(parse(proc.stdout.decode(), strict=True)))
                proc = self.native(declared, "--validate", "--diagnostics", "--no-includes")
                self.assertEqual((proc.returncode, json.loads(proc.stdout)), (0, []))
            for root in trees:
                op, = root["statements"]
                layer, = op["operands"]
                by, = op["modifiers"]
                self.assertEqual((op["op"], layer["name"], offsets(layer)), ("SHIFT", m[1].upper(), m.span(1)))
                self.assertEqual((by["kind"], offsets(by)), ("BY", (m.start(2), m.end(4))))
                self.assertEqual([(a["value"], offsets(a)) for a in by["arguments"]],
                                 [(float(m[k].strip("()")), m.span(k)) for k in (3,4)])
        comment = blocks[2]
        self.assertFalse(parse(comment, strict=True).statements)
        executable, = [line[2:].strip() for line in comment.splitlines() if re.match(r"^//\s*SHIFT\b", line, re.I)]
        with self.assertRaisesRegex(ParseError, "a y offset"):
            parse(executable, strict=True)
        if self.exe:
            self.assertNotEqual(self.native(executable, "--ast").returncode, 0)
