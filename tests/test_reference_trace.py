"""Read complete comparison examples from the external reference; no deck text is distributed."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from svrf_parser import parse, validate_svrf
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import DIRECT_EXAMPLES, ExampleBlocks, reference_pages


def qualified(group, atom):
    return (rf"(?P<{group}>(?P<{group}v>{atom})"
            rf"(?:\s*\(\s*(?P<{group}p>\w+)\s*\))?)")


_ROW = re.compile(r"TRACE\s+PROPERTY\s+(?P<device>\w+(?:\(\w+\))?)\s+"
                  +qualified("src", r"\w+")+r"\s+"+qualified("dst", r"\w+")
                  +r"(?:\s+"+qualified("below", r"\d+(?:\.\d+)?")+r")?"
                  +r"(?:\s+"+qualified("above", r"\d+(?:\.\d+)?")+r")?"
                  +r"(?:\s+(?P<absolute>ABSOLUTE))?"
                  +r"(?:\s+(?P<cells>(?P<neg>NO\s+)?CELL\s+LIST\s+(?P<list>\w+)))?", re.I)


def expected(line, base):
    m = _ROW.fullmatch(line.rstrip())
    assert m is not None
    def at(k):
        a,b = m.span(k)
        return a+base,b+base
    fields = []
    for key,role in (("src","SOURCE"), ("dst","LAYOUT"), ("below","TOLERANCE1"), ("above","TOLERANCE2")):
        if not m[key]:
            continue
        v, p = key+"v", key+"p"
        val = ("NumberLiteral",float(m[v])) if key in {"below","above"} else ("TraceName",m[v])
        fields.append((role, at(key), (*val,at(v)), ("TraceName",m[p],at(p)) if m[p] else None))
    if m["absolute"]:
        fields.append(("ABSOLUTE",at("absolute"),None,None))
    if m["cells"]:
        fields.append(("NO CELL LIST" if m["neg"] else "CELL LIST",at("cells"),("TraceName",m["list"],at("list")),None))
    return m["device"], (base,base+m.end()), fields


def observed(n):
    def atom(a):
        return (a["type"],a.get("name",a.get("value")),offsets(a)) if a else None
    return n["device"], offsets(n), [(f["kind"],offsets(f),atom(f["value"]),atom(f["parameter"])) for f in n["args"]]


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceTrace(CrossParserChecks):
    def test_macro_program_keeps_selector_parameters_and_body(self):
        pages = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]),titles={"TRACE PROPERTY"},all_pre=True)
        seen = 0
        for _, blocks in pages:
            for src in blocks:
                if not re.match(r"(?i)\s*DMACRO\s",src):
                    continue
                tree, _ = self.trees(src)
                macro, first, second = tree.statements
                statement, = macro.body
                head = re.search(r"(?i)TRACE\s+PROPERTY\s+(\w+)\((\w+)\)",src)
                self.assertEqual((statement.selector.component_type.name,statement.selector.component_subtype.name),
                                 head.groups())
                self.assertEqual(statement.args[0].value,src[src.index("["):src.rindex("]")+1])
                self.assertEqual((first.name,second.name),(macro.name,macro.name))
                self.check(src)
                # Replay a known call. The program conflicts at its actual device argument.
                repeated = src + "\n" + first.source_text
                index = macro.params.index(statement.selector.component_type.name.upper())
                arg = first.arguments[index]
                start = len(src) + 1 + arg.start_offset - first.start_offset
                self.check_diagnostics(repeated,[("semantic.trace_property.duplicate_rule","error",start,
                                                  start + arg.end_offset - arg.start_offset)])
                seen += 1
        self.assertEqual(seen,1)

    def test_prose_examples_rejected_at_the_later_rule(self):
        pages = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={"TRACE PROPERTY", "LVS CELL LIST"}, all_pre=True)
        counts = {"duplicate_rule": 0, "mixed_program": 0}
        for title, blocks in pages:
            for src in blocks:
                rows = list(re.finditer(r"(?im)^\s*TRACE\s+PROPERTY\s+(?P<device>\w+(?:\(\w+\))?)\s+(?P<next>\w+|\[)",src))
                if len(rows) != 2:
                    continue
                if title == "LVS CELL LIST" and "disallowed" in src.lower():
                    self.assertEqual((rows[0]["device"],rows[0]["next"]),(rows[1]["device"],rows[1]["next"]))
                    scopes = re.findall(r"(?im)^\s*TRACE[^\n]*?CELL LIST\s+(\w+)",src)
                    self.assertTrue(len(scopes)==2 and scopes[0]==scopes[1])
                    kind, site = "duplicate_rule", "next"
                elif title == "TRACE PROPERTY" and sum(m["next"]=="[" for m in rows)==1:
                    self.assertEqual(rows[0]["device"].split("(")[0],rows[1]["device"].split("(")[0])
                    kind, site = "mixed_program", "device"
                else:
                    continue
                self.trees(src)
                self.check_diagnostics(src,[("semantic.trace_property."+kind,"error",*rows[1].span(site))])
                counts[kind] += 1
        self.assertEqual(counts, {"duplicate_rule":1, "mixed_program":2})

    def test_numbered_program_preserves_all_body_text(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        todo = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))["topics"][:]
        while todo:
            page = todo.pop()
            if page["title"] == "Sample Trace Property Program":
                break
            todo.extend(page.get("children", ()))
        else:
            self.fail("Trace language sample chapter missing")
        code = ExampleBlocks(all_pre=True)
        code.feed((root/page["href"].replace("\\","/")).read_text(encoding="utf-8"))
        lines = "".join(code.blocks[0]).replace(chr(160)," ").splitlines()
        src, numbered = [], 0
        for line in lines:
            number = re.fullmatch(r"\s*(\d+)   (.*)",line)
            if number:
                numbered += 1
                self.assertEqual(int(number[1]),numbered)
                src.append(number[2])
            else:
                self.assertTrue(line[:1].isspace() and line.strip())
                src.append(line)  # A wrapped function call has no line-number column.
        self.assertEqual((numbered,len(src)),(28,29))
        s = "\n".join(src)
        a, b = s.index("["), s.rindex("]")+1
        tree = parse(s,strict=True)
        trees, outputs = [tree.to_dict(True)], [SvrfPrinter().emit(tree)]
        exe = os.environ.get("SVRF_NATIVE_EXE")
        if exe:
            for mode in (("--ast","--spans"),("--format",)):
                r = subprocess.run([exe,"--strict",*mode,"-"],input=s.encode(),capture_output=True,timeout=30)
                self.assertEqual(r.returncode,0)
                if mode[0]=="--ast":
                    trees.append(json.loads(r.stdout))
                else:
                    outputs.append(r.stdout.decode())
        for t in trees:
            stmt, = t["statements"]
            proc, = stmt["args"]
            self.assertTrue(stmt["type"]=="TraceProperty" and proc["kind"]=="COMPUTATION"
                            and proc["value"]==s[a:b] and offsets(proc)==(a,b))
        for out in outputs:
            self.assertTrue(s[a:b] in out and tree.structurally_equal(parse(out,strict=True)))

    def test_original_comparison_fields_and_locations(self):
        examples = count = 0
        exe = os.environ.get("SVRF_NATIVE_EXE")
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            if title != "TRACE PROPERTY":
                continue
            for i in DIRECT_EXAMPLES[title]:
                s = blocks[i-1]
                with self.subTest(example=i):
                    base = 0
                    want, lists, local = [], set(), set()
                    for line in s.splitlines(keepends=True):
                        if line.upper().startswith("TRACE "):
                            item = expected(line,base)
                            want.append(item)
                            lists.update(v[2][1] for v in item[2] if v[0].endswith("CELL LIST"))
                        elif line.strip():
                            head = line.split()
                            self.assertEqual(head[:3],["LVS","CELL","LIST"])
                            local.add(head[3])
                        base += len(line)
                    declared = "".join(f"LVS CELL LIST {name} testCell{i}\n" for i, name in enumerate(sorted(lists-local)))+s
                    tree = parse(s,strict=True)
                    trees, outputs = [tree.to_dict(True)], [SvrfPrinter().emit(tree)]
                    self.assertFalse(validate_svrf(declared,strict=True,follow_includes=False).diagnostics)
                    if exe:
                        def native(src,*args):
                            r = subprocess.run([exe,"--strict",*args,"-"],input=src.encode(),capture_output=True,timeout=30)
                            self.assertEqual(r.returncode,0)
                            return r.stdout
                        trees.append(json.loads(native(s,"--ast","--spans")))
                        outputs.append(native(s,"--format").decode())
                        self.assertEqual(json.loads(native(declared,"--validate","--no-includes","--diagnostics")),[])
                    for t in trees:
                        self.assertTrue([observed(n) for n in t["statements"] if n["type"]=="TraceProperty"]==want,
                                        "Device, property, tolerance, option or source position differs")
                    for out in outputs:
                        self.assertTrue(tree.structurally_equal(parse(out,strict=True)))
                    count += len(want)
                    examples += 1
        self.assertEqual((examples,count),(19,35))
