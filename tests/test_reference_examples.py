"""Optional conformance checks using locally installed reference examples."""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import SVRFError
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from svrf_parser.svrf_spec.dictionary_source import build_dictionary, dictionary_leaves
from svrf_parser.tokens import TokenType as T
from tests.reference_worked import DECKS as _DECKS, VALIDATE as _VALIDATE, ExampleBlocks as _ExampleBlocks
from tests.reference_worked import DIRECT_EXAMPLES, POSITIONAL_NUMBER, WorkedInventory, evidence_counts, reference_pages


class EvidenceSelectionTests(unittest.TestCase):
    def test_whole_blocks_are_selected_independently_of_the_parser(self):
        inventory = WorkedInventory([("COMMAND ONE", "statement", "COMMAND ONE", ["ON", "OFF"], 0),
                                     ("COMMAND", "statement", "COMMAND", None, 1),
                                     ("POINTER", "reference", None, None, 0)])
        self.assertEqual(inventory.select("COMMAND ONE", "command ONE On // comment\ncommand one OFF")[0], "closed")
        self.assertEqual(inventory.select("COMMAND", "command Name 7"), ("positional", (("command", "Name", "7"),)))
        for value in ("0.125", ".25", "2.5e-3", "1E+4"):
            self.assertEqual(inventory.select("COMMAND", "command " + value)[0], "positional")
        for value in ("1.2.3", "1+2", "2.0E", "3.5V", "..."):
            self.assertIsNone(inventory.select("COMMAND", "command " + value)[0])
        for title, text in (("COMMAND", "command one on"), ("COMMAND", "command ..."), ("COMMAND", "// empty"),
                            ("COMMAND ONE", "command one on\nOUTPUT: something"), ("COMMAND", "command 'two words'")):
            self.assertEqual(inventory.select(title, text), (None, ()))
        details = {}
        counts = evidence_counts([("COMMAND", ["COMMAND Arg", "OUTPUT: something"]), ("COMMAND ONE", [])], inventory,
                                 by_topic=details)
        self.assertEqual((counts["topics"], counts["topics_with_examples"], counts["example_blocks"],
                          counts["selected_topics"], counts["selected_blocks"]), (2, 1, 2, 1, 1))
        self.assertEqual(details["COMMAND"], {"available_blocks": 2, "selected_indices": {"positional": [1]}})
        self.assertEqual(counts["by_kind"]["statement"], {"with_examples": 1, "selected": 1})
        counts = evidence_counts([("COMMAND ONE", []), ("POINTER", []), ("UNKNOWN", [])], inventory)
        self.assertEqual(counts["without_examples"], {"with_usage": 1, "without_usage": 1, "unindexed": 1})
        self.assertEqual(counts["selected_topics"], 0)


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "external reference not configured")
class WorkedExamplesTests(unittest.TestCase):
    def test_copy_sources_and_connectivity_sets_in_reference(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        native = os.environ.get("SVRF_NATIVE_EXE")
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topic = next(t for t in dictionary_leaves(toc) if t["title"].upper() == "COPY")
        page = (root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8")
        marked, all_pre = _ExampleBlocks(), _ExampleBlocks(all_pre=True)
        for h in (marked, all_pre):
            h.feed(page)
            h.close()
        for index in DIRECT_EXAMPLES["COPY"]:
            s = "".join(marked.blocks[index-1]).replace("\xa0", " ")
            expected = []
            for row in re.finditer(r"[^\r\n]+", s):
                for m in re.finditer(r"\bCOPY\s+([A-Za-z_]\w*)", row[0].partition("//")[0], re.I):
                    expected.append((m[1].upper(), row.start()+m.start(1), row.start()+m.end(1)))
            tree = parse(s, strict=True)
            got = [(n.operand.name, n.operand.start_offset, n.operand.end_offset)
                   for n in tree.walk() if isinstance(n, ast.UnaryOp) and n.op == "COPY"]
            self.assertTrue(expected and got == expected, "Incorrect COPY operands in the reference")
            if native:
                p = subprocess.run([native, "--strict", "--ast", "--spans", "-"], input=s.encode(),
                                   capture_output=True, timeout=30)
                self.assertEqual(p.returncode, 0)
                pending, got = [json.loads(p.stdout)], []
                while pending:
                    item = pending.pop()
                    if isinstance(item, list):
                        pending.extend(reversed(item))
                    elif isinstance(item, dict):
                        if item.get("type") == "UnaryOp" and item["op"] == "COPY":
                            v = item["operand"]
                            got.append((v["name"], v["span"]["start_offset"], v["span"]["end_offset"]))
                        else:
                            pending.extend(reversed(item.values()))
                self.assertTrue(got == expected, "Native COPY operands differ from the original reference positions")

        # The description contrasts two actual connectivity sets; neither is a
        # marked example. Add declarations and one use, not a rewritten deck.
        cases = []
        for block in all_pre.blocks:
            s = "".join(block).replace("\xa0", " ")
            rows = re.findall(r"(?im)^[ \t]*(\w+)[ \t]*=[ \t]*COPY[ \t]+(\w+)", s)
            hard = re.findall(r"(?im)^[ \t]*CONNECT[ \t]+(\w+)[ \t]+(\w+)", s)
            if len(rows) != 2 or len(hard) != 1:
                continue
            (first, base), (second, other) = rows
            self.assertTrue(first == hard[0][0] and other in {first, base})
            same = other == base
            cases.append(same)
            prefix = f"LAYER {base} 1\nLAYER {hard[0][1]} 2\nLAYER AuditLower 3\n"
            for query, expected in ((f"SCONNECT {second} AuditLower", None if same else "upper_unconnected"),
                                    (f"SCONNECT {hard[0][1]} {second}", "lower_role" if same else None)):
                text = prefix + s + "\n" + query
                ds = validate_svrf(text, strict=True, follow_includes=False).diagnostics
                a = text.rindex(second)
                want = [("semantic.connect."+expected, a, a+len(second))] if expected else []
                self.assertTrue([(d.code, d.start_offset, d.end_offset) for d in ds] == want,
                                "Unexpected connectivity for the reference COPY set")
                if native:
                    p = subprocess.run([native, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                       input=text.encode(), capture_output=True, timeout=30)
                    self.assertEqual(p.returncode, int(bool(want)))
                    self.assertTrue([(d["code"], d["start_offset"], d["end_offset"])
                                     for d in json.loads(p.stdout)] == want, "Native COPY set differs")
        self.assertEqual(sorted(cases), [False, True])
        # In this printed block a line comment consumes the closing brace.
        broken = "".join(marked.blocks[1])
        self.assertTrue(any("}" in line.partition("//")[2] for line in broken.splitlines()))
        with self.assertRaises(SVRFError):
            parse(broken, strict=True)
        if native:
            p = subprocess.run([native, "--strict", "--ast", "-"], input=broken.encode(), capture_output=True, timeout=30)
            self.assertNotEqual(p.returncode, 0)

    def test_cell_property_names_and_groups_in_reference(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topics = {n["title"].upper(): n for n in dictionary_leaves(toc)}
        head = re.compile(r"\b(?:NOT[ \t]+)?(?:WITH[ \t]+(?:PLACEMENT[ \t]+)?PROPERTY|INSIDE[ \t]+PLACEMENT)\b", re.I)
        name = re.compile(r'''"[^"]*"|'[^']*'|\S+''')
        count = 0
        for title in ("INSIDE CELL", "NOT INSIDE CELL", "SVRF PROPERTY"):
            html = _ExampleBlocks(all_pre=True)
            html.feed((root / topics[title]["href"].replace("\\", "/")).read_text(encoding="utf-8"))
            for index, block in enumerate(html.blocks, 1):
                src = "".join(block).replace("\xa0", " ")
                # In these blocks each property/placement list ends at the next head or line end.
                expected = []
                for line in re.finditer(r"[^\r\n]+", src):
                    text = line[0].partition("//")[0]
                    matches = list(head.finditer(text))
                    for j, m in enumerate(matches):
                        end = matches[j+1].start() if j+1 < len(matches) else len(text)
                        values = [(v[0].strip("\"'"), line.start()+v.start(), line.start()+v.end())
                                  for v in name.finditer(text, m.end(), end)]
                        expected.append((" ".join(m[0].upper().split()), values))
                if not expected:
                    continue
                with self.subTest(topic=title, example=index):
                    tree = parse(src, strict=True)
                    got = [(m.kind, [(a.name if isinstance(a, ast.LayerRef) else a.value, a.start_offset, a.end_offset)
                                      for a in m.arguments]) for m in tree.walk() if isinstance(m, ast.CellFilter)]
                    self.assertTrue(got == expected, "Reference filter names, boundaries or locations differ")
                    if exe := os.environ.get("SVRF_NATIVE_EXE"):
                        p = subprocess.run([exe, "--strict", "--ast", "--spans", "-"], input=src.encode(),
                                           capture_output=True, timeout=30)
                        self.assertEqual(p.returncode, 0)
                        mods = [m for s in json.loads(p.stdout)["statements"] if "expression" in s
                                for m in s["expression"]["modifiers"] if isinstance(m, dict) and m["type"] == "CellFilter"]
                        got = [(m["kind"], [(v.get("name", v.get("value")), v["span"]["start_offset"],
                                             v["span"]["end_offset"]) for v in m["arguments"]]) for m in mods]
                        self.assertTrue(got == expected, "Native filter names, boundaries or locations differ")
                count += 1
        self.assertEqual(count, 8)

    def test_complete_keyword_and_positional_examples(self):
        from decimal import Decimal

        def field(word):
            text = str(word)
            return Decimal(text) if POSITIONAL_NUMBER.fullmatch(text) else text.upper()

        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        inventory = WorkedInventory(build_dictionary(root))
        native = os.environ.get("SVRF_NATIVE_EXE")
        labels, paths, trees, closed = [], [], [], []
        counts = {"closed": 0, "positional": 0}
        selected = set()
        with tempfile.TemporaryDirectory() as tmp:
            for title, blocks in reference_pages(root):
                for i, source in enumerate(blocks, 1):
                    kind, rows = inventory.select(title, source)
                    if kind or i in _DECKS.get(title, ()):
                        selected.add((title, i))
                    if not kind:
                        continue
                    counts[kind] += 1
                    with self.subTest(topic=title, example=i):
                        tree = parse(source, strict=True)
                        expected = [tuple(field(w) for w in row) for row in rows]
                        def words(n):
                            yield from n.keywords
                            for arg in n.arguments:
                                if isinstance(arg, ast.GeometryOption):
                                    yield from arg.kind.split()
                                    yield from (v.name if isinstance(v,ast.LayerRef) else v.value for v in arg.arguments)
                                elif isinstance(arg, ast.LayerRef):
                                    yield arg.name
                                else:
                                    yield arg.value if isinstance(arg, (ast.StringLiteral, ast.NumberLiteral)) else arg
                        actual = [tuple(field(word) for word in words(n))
                                  for n in tree.statements if isinstance(n, ast.Directive)]
                        self.assertTrue(len(tree.statements) == len(rows) and actual == expected,
                                        "Incorrect statement kind, boundary, or argument spelling")
                        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)),
                                        "Format/reparse changed the reference directive")
                        if kind == "closed":
                            ds = validate_svrf(source, strict=True, follow_includes=False).diagnostics
                            self.assertFalse(bool(ds), "Unexpected diagnostic on a documented keyword choice")
                        if native:
                            path = Path(tmp)/str(len(paths))
                            path.write_bytes(source.encode())
                            if kind == "closed":
                                closed.append(path)
                            paths.append(path)
                            labels.append((title, i))
                            trees.append(json.loads(json.dumps(tree.to_dict(False))))
            self.assertEqual(counts, {"closed": 107, "positional": 20})
            # A move from positional checks to typed fixtures must not lose examples.
            self.assertGreaterEqual(len(selected), 1621)
            self.assertGreaterEqual(len({title for title, _ in selected}), 668)
            if not native:
                return

            def batch(args, files):
                proc = subprocess.run([native, "--strict", *args, "--files-from", "-"],
                                      input=("\n".join(map(str, files))+"\n").encode(), capture_output=True, timeout=90)
                self.assertEqual(proc.returncode, 0)
                rows = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual(len(rows), len(files))
                return rows

            for label, got, want in zip(labels, batch(["--ast"], paths), trees):
                with self.subTest(topic=label[0], example=label[1]):
                    self.assertTrue(got == want, "Native reference AST differs")
            ds = batch(["--validate", "--no-includes", "--no-classify-external", "--diagnostics"], closed)
            self.assertTrue(all(not row for row in ds), "Unexpected native diagnostic on a keyword choice")

    def test_incremental_waiver_on_reference_derivation(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topic = next(n for n in dictionary_leaves(toc) if n["title"].upper() == "DRC INCREMENTAL CONNECT")
        html = _ExampleBlocks(all_pre=True)
        html.feed((root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        count = 0
        for block in html.blocks:
            src = "".join(block).replace("\xa0", " ").strip()
            lines = src.splitlines()
            if len(lines) != 2 or not re.match(r"(?i)\s*\w+\s*=\s*NET\b", lines[0]):
                continue
            use = re.fullmatch(r"(?i)\s*CONNECT\s+(\w+)\s*", lines[1])
            self.assertIsNotNone(use)
            for setting in ("", "NO", "YES"):
                text = (f"DRC INCREMENTAL CONNECT {setting}\n" if setting else "") + src
                at = text.rindex(lines[1]) + use.start(1)
                expected = [] if setting == "YES" else [("semantic.connect.dependent_layer", at, at+len(use[1]))]
                ds = validate_svrf(text, follow_includes=False).diagnostics
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds if d.code.endswith("dependent_layer")], expected)
                if exe := os.environ.get("SVRF_NATIVE_EXE"):
                    p = subprocess.run([exe, "--validate", "--no-includes", "--diagnostics", "-"],
                                       input=text.encode(), capture_output=True, timeout=30)
                    self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in json.loads(p.stdout)
                                      if d["code"].endswith("dependent_layer")], expected)
            count += 1
        self.assertGreater(count, 0)

    def test_undefine_targets_from_compilation_control_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        topics = list(json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))["topics"])
        while topics:
            topic = topics.pop()
            if topic["title"] == "About Conditional Directives for Compilation Control":
                break
            topics.extend(topic.get("children", ()))
        else:
            self.fail("Missing compilation-control reference topic")
        html = _ExampleBlocks(all_pre=True)
        html.feed((root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        rows, wanted = [], []
        for block in html.blocks:
            for m in re.finditer(r"(?im)^[ \t]*(#UNDEFINE[ \t]+(\$?\w+))(?=[ \t]*(?://|$))",
                                 "".join(block).replace("\xa0", " ")):
                rows.append(m[1])
                wanted.append(m[2] if m[2].startswith("$") else m[2].upper())
        self.assertEqual((len(rows), sum(n.startswith("$") for n in wanted)), (8, 1))
        src = "\n".join(rows)
        tree = parse(src, strict=True)
        self.assertEqual([n.arguments for n in tree.statements], [[n] for n in wanted])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        if exe := os.environ.get("SVRF_NATIVE_EXE"):
            result = subprocess.run([exe, "--strict", "--ast", "-"], input=src.encode(), capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0)
            self.assertEqual([n["arguments"] for n in json.loads(result.stdout)["statements"]], [[n] for n in wanted])

    def test_soft_connectivity_constraints_in_reference_text(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topic = next(n for n in dictionary_leaves(toc) if n["title"].upper() == "SCONNECT")
        html = _ExampleBlocks(all_pre=True)
        html.feed((root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        native = os.environ.get("SVRF_NATIVE_EXE")
        self.assertEqual(len(html.blocks), 18)
        # The reference shows legal and forbidden models in its description,
        # not just in the final Examples section. Test only the connectivity rows.
        bad = {5: ((2, "lower_role"), (3, "lower_role")), 9: ((3, "contact_priority"),),
               12: ((3, "contact_priority"),), 13: ((5, "chain_priority"),), 14: ((4, "chain_priority"),)}
        for index, block in enumerate(html.blocks[2:], 3):
            with self.subTest(block=index):
                rows = re.findall(r"(?im)^[ \t]*(S?CONNECT\b[^\r\n]*)", "".join(block).replace("\xa0", " "))
                self.assertTrue(rows)
                names, uppers, donors = {}, set(), set()
                tails = []
                for row in rows:
                    words = Lexer(row).tokens()[:-1]
                    tails.append((words[-1].offset, words[-1].end_offset))
                    fields = [t.value for t in words[1:] if t.type == T.IDENT]
                    operands = fields[:next((i for i, v in enumerate(fields) if v in {"BY", "LINK"}), len(fields))]
                    names.update(dict.fromkeys(operands))
                    if "BY" in fields:
                        names[fields[fields.index("BY")+1]] = None
                    if words[0].value == "SCONNECT":
                        uppers.add(operands[0])
                        donors.update(operands[1:])
                    else:
                        donors.update(operands)
                prefix = "".join(f"LAYER {k} {i}\n" for i, k in enumerate(names, 1))
                # Two illustrations omit the initial hard connection from the surrounding prose.
                self.assertEqual(len(uppers - donors), {5: 2, 10: 1}.get(index, 0))
                prefix += "".join(f"CONNECT {k}\n" for k in sorted(uppers - donors))
                text = prefix + "\n".join(rows)
                expected = []
                for row_num, code in bad.get(index, ()):
                    start = len(prefix) + sum(len(row)+1 for row in rows[:row_num-1])
                    a, b = tails[row_num-1]
                    expected.append(("semantic.connect."+code, start+a, start+b))
                result = validate_svrf(text, strict=True, follow_includes=False)
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in result.diagnostics], expected)
                if native:
                    proc = subprocess.run([native, "--strict", "--no-includes", "--validate", "--diagnostics", "-"],
                                          input=text.encode(), capture_output=True, timeout=30)
                    self.assertEqual(proc.returncode, int(bool(expected)))
                    self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in json.loads(proc.stdout)], expected)

    def test_connectivity_rows_in_original_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topics = {n["title"].upper(): n for n in dictionary_leaves(toc)}
        native = os.environ.get("SVRF_NATIVE_EXE")
        for topic, counts in (("CONNECT", (4, 2, 1, 2, 0)), ("SCONNECT", (2, 2))):
            html = _ExampleBlocks()
            html.feed((root / topics[topic]["href"].replace("\\", "/")).read_text(encoding="utf-8"))
            html.close()
            self.assertEqual(len(html.blocks), len(counts))
            for index, (block, count) in enumerate(zip(html.blocks, counts), 1):
                with self.subTest(topic=topic, example=index):
                    source = "".join(block).replace("\xa0", " ")
                    expected = []
                    for match in re.finditer(r"(?im)^[ \t]*(S?CONNECT\b[^\r\n]*)", source):
                        words = Lexer(match[1]).tokens()[:-1]
                        layers, via, link = [], None, None
                        i = 1
                        while i < len(words):
                            word = words[i]
                            if word.value == "BY":
                                via = words[i+1].value
                                i += 2
                            elif word.value == "LINK":
                                value = words[i+1]
                                link = value.value if value.type == T.STRING else value.raw
                                i += 2
                            else:
                                self.assertEqual(word.type, T.IDENT)
                                layers.append(word.value)
                                i += 1
                        expected.append((words[0].value == "SCONNECT", layers, via, link, False,
                                         match.start(1), match.start(1) + words[-1].end_offset))
                    self.assertEqual(len(expected), count)
                    # Some complete blocks contain printed omissions or unrelated diagnostics.
                    nodes = [s for s in parse(source).statements if isinstance(s, ast.Connect)]
                    self.assertTrue([(s.soft, s.layers, s.via_layer, s.link_name, s.abut_also,
                                      s.start_offset, s.end_offset) for s in nodes] == expected,
                                    "Connectivity fields or original extent differ from the reference")
                    rows = "\n".join(source[a:b] for *_, a, b in expected)
                    doc = parse(rows, strict=True)
                    self.assertTrue(doc.structurally_equal(parse(SvrfPrinter().emit(doc), strict=True)))
                    if native:
                        proc = subprocess.run([native, "--ast", "--spans", "-"], input=source.encode(),
                                              capture_output=True, timeout=30)
                        native_nodes = [s for s in json.loads(proc.stdout)["statements"] if s["type"] == "Connect"]
                        self.assertTrue(proc.returncode == 0 and
                                        [(s["soft"], s["layers"], s["via_layer"], s["link_name"], s["abut_also"],
                                          s["span"]["start_offset"], s["span"]["end_offset"]) for s in native_nodes] == expected,
                                        "Native connectivity fields or original extent differ")

    def test_def_operation_fragments(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        topic = next(n for n in dictionary_leaves(toc) if n["title"].upper() == "DFM RDB DEF")
        html = _ExampleBlocks()
        html.feed((root / topic["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        html.close()
        native = os.environ.get("SVRF_NATIVE_EXE")
        for index, counts in enumerate(((7,), (9,), (9, 9))):
            with self.subTest(example=index+1):
                source = "".join(html.blocks[index]).replace("\xa0", " ")
                tree = parse(source, strict=True)
                self.assertEqual([len(op.operands) for op in tree.statements], list(counts))
                rows = [n for n in tree.walk() if isinstance(n, ast.RdbDefLayerMap)]
                expected = re.findall(r"^\s*LAYERMAP\s+(\S+)\s+(\S+)\s+(\S+)", source, re.I | re.M)
                self.assertEqual(len(rows), sum(counts))
                self.assertTrue([(r.output.value, r.object_type, r.layer.name) for r in rows]
                                == [(out, obj.upper(), layer.upper()) for out, obj, layer in expected],
                                "DEF mapping fields differ from the reference")
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
                names = dict.fromkeys(layer.upper() for _, _, layer in expected)
                wrapped = "".join(f"LAYER {name} {n}\n" for n, name in enumerate(names, 1)) + "Example {\n" + source + "\n}"
                if native:
                    proc = subprocess.run([native, "--strict", "--ast", "-"], input=source.encode(), capture_output=True, timeout=30)
                    self.assertTrue(proc.returncode == 0 and json.loads(proc.stdout) == json.loads(json.dumps(tree.to_dict(False))),
                                    "Native DEF operation fragment differs")
                    formatted = subprocess.run([native, "--strict", "--format", "-"], input=source.encode(), capture_output=True, timeout=30)
                    self.assertTrue(formatted.returncode == 0 and tree.structurally_equal(parse(formatted.stdout.decode(), strict=True)),
                                    "Native DEF formatting changed a reference operation")
                for strict in (False, True):
                    ds = validate_svrf(wrapped, strict=strict, follow_includes=False).diagnostics
                    self.assertEqual([(d.code, d.severity) for d in ds],
                                     [("semantic.rdb.def_example_spelling", "error" if strict else "warning")] if index == 2 else [])
                    if ds:
                        self.assertTrue(wrapped[ds[0].start_offset:ds[0].end_offset].upper().startswith("NETMODE "))
                    if native:
                        args = ["--strict"] if strict else []
                        proc = subprocess.run([native, *args, "--validate", "--no-includes", "--diagnostics", "-"],
                                              input=wrapped.encode(), capture_output=True, timeout=30)
                        self.assertEqual(proc.returncode, int(strict and bool(ds)))
                        self.assertEqual([(v["code"], v["severity"], v["start_offset"], v["end_offset"]) for v in json.loads(proc.stdout)],
                                         [(d.code, d.severity, d.start_offset, d.end_offset) for d in ds])

    def test_standalone_reference_examples(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        native = os.environ.get("SVRF_NATIVE_EXE")
        pages = dict(reference_pages(root, titles=_DECKS))
        for title, indices in _DECKS.items():
            blocks = pages[title]
            for index in indices:
                with self.subTest(topic=title, example=index):
                    self.assertGreaterEqual(len(blocks), index)
                    source = blocks[index-1]
                    try:
                        tree = parse(source, strict=True)
                    except SVRFError:
                        tree = None
                    self.assertIsNotNone(tree, "Worked example did not parse strictly")
                    self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)),
                                    "Formatting changed the curated reference example")
                    if index == 2 and title in ("LVS CENTER DEVICE PINS", "LVS NETLIST INTERNALLY FLOATING PINS"):
                        rows = tree.statements
                        self.assertEqual(len(rows), 2 if title == "LVS CENTER DEVICE PINS" else 1)
                        for statement in rows:
                            self.assertIsInstance(statement, ast.Directive)
                            self.assertEqual(statement.keywords, ["LAYOUT", "NETLIST"])
                        if len(rows) == 2:
                            self.assertEqual(rows[0].arguments, ["PIN", "LOCATIONS", "YES"])
                        self.assertEqual(len(rows[-1].arguments), 2)
                        self.assertEqual(rows[-1].arguments[0], "WRITE")
                        self.assertTrue(rows[-1].arguments[1])
                    if title == "DENSITY":
                        grids = [n for n in tree.walk() if isinstance(n, ast.DensityDimensions)]
                        matches = list(re.finditer(r"\b(WINDOW|STEP)\s+([\d.]+)(?:[ \t]+(\(-\d+\)|-\d+))?", source, re.I))
                        self.assertTrue(matches and len(matches) == len(grids))
                        for m, grid in zip(matches, grids):
                            self.assertEqual((grid.kind, grid.start_offset, grid.end_offset), (m[1].upper(), *m.span()))
                            if not m[3]:
                                self.assertEqual([v.value for v in grid.values], [float(m[2])])
                            elif m[3].startswith("("):
                                self.assertEqual([v.value for v in grid.values], [float(m[2]), float(m[3][1:-1])])
                            else:
                                value, = grid.values
                                self.assertEqual((value.op, value.left.value, -value.right.value), ("-", float(m[2]), float(m[3])))
                        reports = [n for n in tree.walk() if isinstance(n, ast.DensityReport)]
                        destinations = re.findall(r"\bRDB\s+(?:(ONLY)\s+)?(\S+)", source, re.I)
                        self.assertTrue([(n.only, n.destination) for n in reports] == [(bool(k), v) for k, v in destinations])
                        ds = validate_svrf(source, strict=True, follow_includes=False).diagnostics
                        findings = sorted((d.code, d.start_offset, d.end_offset) for d in ds if d.code.startswith("semantic.density."))
                        want = []
                        if index == 3:
                            step = matches[-1]
                            want = [("semantic.density.dimension", *step.span(3)), ("semantic.density.step", *step.span(2))]
                        self.assertEqual(findings, want)
                        if native:
                            proc = subprocess.run([native, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                                  input=source.encode(), capture_output=True, timeout=30)
                            fields = json.loads(proc.stdout)
                            self.assertEqual(sorted((d["code"], d["start_offset"], d["end_offset"]) for d in fields
                                                    if d["code"].startswith("semantic.density.")), want)
                            fmt = subprocess.run([native, "--strict", "--format", "-"], input=source.encode(),
                                                 capture_output=True, timeout=30)
                            self.assertTrue(fmt.returncode == 0 and tree.structurally_equal(parse(fmt.stdout.decode(), strict=True)))
                    if title in {"AND", "OR"} and index in DIRECT_EXAMPLES[title]:
                        # These particular blocks use two simple names per operation. Read their order
                        # and positions from the original rows, not from the lexer or the formatter.
                        expected = []
                        for row in re.finditer(r"[^\r\n]+", source):
                            body = row[0].partition("//")[0]
                            rhs = body.partition("=")[2] if "=" in body else body
                            base = row.start() + len(body) - len(rhs)
                            words = list(re.finditer(r"\S+", rhs))
                            if title not in {w[0].upper() for w in words}:
                                continue
                            names, flags = [], []
                            for word in words:
                                value = word[0].upper()
                                if value in {"NOT", "CONNECTED", "LVSCAREFUL"}:
                                    flags.append(value)
                                elif value != title:
                                    names.append((value, base + word.start(), base + word.end()))
                            self.assertEqual(len(names), 2)
                            expected.append((names, [" ".join(flags)] if flags else []))
                        actual = []
                        for op in tree.walk():
                            if isinstance(op, (ast.BinaryOp, ast.DRCOp)) and op.op == title:
                                inputs = op.operands if isinstance(op, ast.DRCOp) else (op.left, op.right)
                                actual.append(([(v.name, v.start_offset, v.end_offset) for v in inputs],
                                               op.modifiers if isinstance(op, ast.DRCOp) else []))
                        self.assertTrue(expected and actual == expected, "Boolean operands or qualifiers differ from the source")
                        if native:
                            proc = subprocess.run([native, "--strict", "--ast", "--spans", "-"], input=source.encode(),
                                                  capture_output=True, timeout=30)
                            self.assertEqual(proc.returncode, 0)
                            actual = []
                            for stmt in json.loads(proc.stdout)["statements"]:
                                op = stmt.get("expression", stmt)
                                if op.get("op") == title:
                                    inputs = op["operands"] if op["type"] == "DRCOp" else (op["left"], op["right"])
                                    actual.append(([(v["name"], v["span"]["start_offset"], v["span"]["end_offset"])
                                                    for v in inputs], op.get("modifiers", [])))
                            self.assertTrue(actual == expected, "Native Boolean fields or source positions differ")
                    if title == "DFM DEFAULTS" and index <= 5:
                        # These snippets assume input layers. Two include a deliberate missing filename;
                        # two use single-layer NODAL ALL to illustrate option precedence.
                        prefix = "".join(f"LAYER met{i} {i}\n" for i in range(1, 7))
                        check = validate_svrf(prefix + source, strict=True, follow_includes=False)
                        expected = [] if index == 1 else ["semantic.rdb.layer_count" if index <= 3 else "semantic.rdb.missing_destination"]
                        self.assertEqual([d.code for d in check.diagnostics], expected)
                        if index >= 4:
                            rules = [n for n in check.program.statements if isinstance(n, ast.RuleCheckBlock)]
                            self.assertEqual(check.diagnostics[0].start_offset, rules[2].body[0].start_offset)
                        if native:
                            result = subprocess.run([native, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                                    input=(prefix+source).encode(), capture_output=True, timeout=30)
                            self.assertEqual(result.returncode, int(bool(expected)))
                            self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in json.loads(result.stdout)],
                                             [(d.code, d.start_offset, d.end_offset) for d in check.diagnostics])
                    if title in {"NET", "NOT NET"}:
                        selections = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == title]
                        self.assertEqual([len(n.operands) for n in selections], [2, 2] if title == "NET" else [3])
                        self.assertTrue(all(isinstance(s, ast.StringLiteral) for n in selections for s in n.operands[1:]))
                    if title == "DFM PATTERN MATCH":
                        selections = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == title]
                        self.assertEqual(len(selections), 5)
                        self.assertTrue(all(len(n.operands) == 1 and isinstance(n.operands[0], ast.MacroCall) for n in selections))
                        self.assertEqual([n.modifiers[0].keywords[0] for n in selections],
                                         ["BBOX_MARKER", "MATCHED_MARKER", "DRAWN_MARKER", "MATCHED_MARKER", "MATCHED_MARKER"])
                        self.assertEqual(sum(isinstance(n, ast.PatternMapEntry) for n in tree.walk()), 3)
                        inputs = {(n.operands[0].start_offset, n.operands[0].end_offset)
                                  for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DFM RDB"}
                        # One report in the example refers to a layer that is not defined in the deck.
                        check = validate_svrf(source, strict=True, follow_includes=False)
                        self.assertEqual([d.code for d in check.diagnostics], ["semantic.reference.undefined"])
                        diag, = check.diagnostics
                        self.assertIn((diag.start_offset, diag.end_offset), inputs)
                        if native:
                            result = subprocess.run([native, "--strict", "--validate", "--no-includes", "--no-classify-external",
                                                     "--diagnostics", "-"], input=source.encode(), capture_output=True, timeout=30)
                            self.assertEqual(result.returncode, 1)
                            self.assertEqual([(v["code"], v["start_offset"], v["end_offset"]) for v in json.loads(result.stdout)],
                                             [(diag.code, diag.start_offset, diag.end_offset)])
                    if title == "DFM RDB ASCII":
                        specs = [v for v in tree.walk() if isinstance(v, ast.RdbAsciiSpec)]
                        self.assertEqual([len(v.layers) for v in specs], [1, 1, 0])
                        for spec in specs:
                            t = spec.template
                            self.assertEqual(t.kind, "INLINE")
                            self.assertTrue(t.value == source[t.start_offset:t.end_offset], "Template text changed")
                        # Block 2 is output, block 3 an external template, and block 4 its referencing clause.
                        for fragment in (blocks[2] + " InputLayer ;", blocks[3]):
                            wrapped = ("R { DFM RDB ASCII OUTPUT FILE out FORMAT SPECS\n"
                                       + fragment + "\nEND FORMAT SPECS\n}").replace("\xa0", " ")
                            part = parse(wrapped, strict=True)
                            if native:
                                result = subprocess.run([native, "--strict", "--ast", "-"], input=wrapped.encode(),
                                                        capture_output=True, timeout=30)
                                self.assertTrue(result.returncode == 0 and
                                                json.loads(result.stdout) == json.loads(json.dumps(part.to_dict(False))),
                                                "ASCII template fragment ASTs differ")
                    if title in {"DFM RDB", "DFM RDB CSG", "DFM RDB GDS/OASIS"}:
                        ops = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op.startswith("DFM RDB")]
                        expected = ([4] if index == 1 else [1, 1, 2]) if title.endswith("OASIS") else [1]
                        self.assertEqual([len(n.operands) for n in ops], expected)
                        self.assertTrue(all(isinstance(n.modifiers[0], ast.RdbDestination) for n in ops))
                        if title.endswith("OASIS") and index == 2:
                            # The second block consists of three operations without their enclosing rule.
                            wrapped = "Example {\n" + blocks[1] + "\n}"
                            part = parse(wrapped, strict=True)
                            self.assertEqual([len(n.operands) for n in part.statements[0].body], [1, 1, 2])
                            if native:
                                result = subprocess.run([native, "--strict", "--ast", "-"], input=wrapped.encode(),
                                                        capture_output=True, timeout=30)
                                self.assertTrue(result.returncode == 0 and
                                                json.loads(result.stdout) == json.loads(json.dumps(part.to_dict(False))),
                                                "RDB operation fragment ASTs differ")
                    if title == "DFM PATTERN MATCH REPORT":
                        reports = [s for rule in tree.walk() if isinstance(rule, ast.RuleCheckBlock)
                                   for s in rule.body if isinstance(s, ast.Directive) and s.keywords == title.split()]
                        self.assertEqual([len(s.arguments) for s in reports], [2] * index)
                    if title == "DFM SPEC PATTERN MATCH LAYER_MAP" and index in DIRECT_EXAMPLES[title]:
                        rows = [n for n in tree.walk() if isinstance(n, ast.PatternMapEntry)]
                        self.assertEqual(len(rows), 2)
                        self.assertTrue(all(isinstance(n.layout, ast.LayerRef) for n in rows))
                        # Blocks 3-5 are alternative MAP clauses, not standalone statements.
                        for part, expected in ((3, (True, True)), (4, (False, False)), (5, (True,))):
                            wrapped = blocks[0] + "\nDFM SPEC PATTERN MATCH LAYER_MAP SampleMap\n" + blocks[part-1]
                            checked = validate_svrf(wrapped, strict=True, follow_includes=False)
                            self.assertFalse(checked.diagnostics, "Layer-map fragment failed validation")
                            rows = [n for n in checked.program.walk() if isinstance(n, ast.PatternMapEntry)]
                            self.assertEqual(tuple(n.layout is not None for n in rows), expected)
                            if native:
                                result = subprocess.run([native, "--strict", "--ast", "-"], input=wrapped.encode("utf-8"),
                                                        capture_output=True, timeout=30)
                                self.assertTrue(result.returncode == 0 and
                                                json.loads(result.stdout) == json.loads(json.dumps(checked.program.to_dict(False))),
                                                "Layer-map fragment ASTs differ")
                                result = subprocess.run([native, "--strict", "--validate", "--no-includes", "--diagnostics", "-"],
                                                        input=wrapped.encode("utf-8"), capture_output=True, timeout=30)
                                self.assertTrue(result.returncode == 0 and json.loads(result.stdout) == [], "Native layer-map validation failed")
                    # These complete examples contain no standalone literal or layer-name statements.
                    self.assertFalse(any(isinstance(s, (ast.LayerRef, ast.NumberLiteral, ast.StringLiteral))
                                         for s in tree.statements), "Operand became a separate top-level statement")
                    standalone = index in _VALIDATE.get(title, ())
                    if standalone:
                        validation = validate_svrf(source, strict=True, follow_includes=False)
                        self.assertTrue(validation.valid and not validation.diagnostics, "Standalone example failed validation")
                    if native:
                        result = subprocess.run([native, "--strict", "--ast", "-"], input=source.encode("utf-8"),
                                                capture_output=True, timeout=30)
                        self.assertEqual(result.returncode, 0, "Native strict parse failed")
                        self.assertTrue(json.loads(result.stdout) == json.loads(json.dumps(tree.to_dict(False))),
                                        "Worked example ASTs differ")
                        if standalone:
                            check = subprocess.run([native, "--strict", "--validate", "--no-includes", "--summary", "-"],
                                                   input=source.encode("utf-8"), capture_output=True, timeout=30)
                            self.assertEqual(check.returncode, 0, "Native standalone validation failed")
                            summary = json.loads(check.stdout)
                            self.assertTrue(summary["valid"] and not summary["diagnostics"], "Unexpected native diagnostics")
