"""Argument ownership, guarded settings and independently read input exception tables."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.layout_exceptions import LEVELS
from svrf_parser.svrf_spec.dictionary_source import dictionary_leaves
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, VALIDATE, ExampleBlocks
from tests.test_reference_numeric import Tables

S = "LAYOUT INPUT EXCEPTION SEVERITY "
D = "LAYOUT INPUT EXCEPTION RDB "
G = "DRC MAGNIFY RESULTS "
M = "DRC CHECK MAP "
P = "LAYOUT PATH LAYER Track"
OUT = "DRC RESULTS DATABASE "
BASE = "LAYER Track 1\n"
CONFLICT = "semantic.preservation.setting_conflict"
EX = "semantic.layout_exception."


class ResultControls(CrossParserChecks):
    def test_global_filename_options_and_boundaries(self):
        for name in ("Out/MiX.rdb", "LIBNAME/report", "PRECISION/report", "12.Output", '"LIBNAME"'):
            src = OUT + name + ' OASIS INDEX NOVIEW PREFIX "MiX" CBLOCK BEST_SPEED USER MERGED\nTail = COPY Track'
            tree, _ = self.trees(src)
            db, tail = tree.statements
            self.assertEqual((db.arguments[0].value, tail.name), (name.strip('"'), "TAIL"))
            self.assertEqual([f.kind for f in db.arguments[1:]], ["OASIS", "INDEX NOVIEW", "PREFIX", "CBLOCK BEST_SPEED", "USER MERGED"])
            self.assertEqual(db.arguments[3].arguments[0].value, "MiX")
            self.assertEqual(src[db.arguments[0].start_offset:db.arguments[0].end_offset], name)
        inc, _ = self.trees(OUT.rstrip() + '\nINCLUDE "Settings"\nGROUP G R')
        self.assertIsInstance(inc.statements[0].arguments[0], ast.Include)
        self.trees(OUT + 'LIBNAME "MiX"\n' + OUT + 'PRECISION 2 400')
        self.check(OUT + "Dir/Path GDS2 APPEND Tail")
        self.check(M + "R GDS2 65536 Out", "semantic.directive.invalid_value", "65536")

    def test_same_file_precision_and_magnification(self):
        for option, family in (("PREC", "precision"), ("MAG", "magnification"), ("MAGX", "magnification"), ("MAGY", "magnification")):
            code = "semantic.check_map." + family + "_conflict"
            left = M + 'A "Report/MiX" ' + option + " (2 * 2)"
            right = M + "B Report/MiX"
            self.check(left + "\n" + right, code, "Report/MiX")
            self.check(right + "\n" + left, code, option + " (2 * 2)")
            self.check(left + "\n" + right + " " + option + " 5", code, option + " 5")
            self.check(left + "\n" + right + " " + option + " 4")
            self.check(left + "\n" + right.replace("MiX", "MIX"))
            self.check(left + "\n" + right.replace("Report/", "Other/"))
            self.check("#IFDEF A\n" + left + "\n#ELSE\n" + right + "\n#ENDIF")
            self.check("#IFDEF A\n" + left + "\n#ENDIF\n" + right, code, "Report/MiX", False, "warning")
        self.check(M + "A Out MAGX 2 MAGY 3\n" + M + "B Out MAGY 3 MAGX 2")
        self.check(M + "A Out MAG 1\n" + M + "B Out MAGY 1", "semantic.check_map.magnification_conflict", "MAGY 1")
        self.check(M + "A Out MAG (0.1 + 0.2)\n" + M + "B Out MAG 0.3")
        self.check("VARIABLE factor 4\n" + M + "A Out PREC factor\n" + M + "B Out PREC 4")
        self.check("VARIABLE factor ENVIRONMENT\n" + M + "A Out PREC factor\n" + M + "B Out PREC 4")

    def test_global_destination_guards_and_duplicates(self):
        global_file, mapping = OUT + 'LIBNAME/out GDSII', M + 'B "LIBNAME/out" MAG 2'
        for left, right in ((global_file, mapping), (mapping, global_file)):
            self.check(left + "\n" + right, "semantic.check_map.global_override", "MAG 2")
        self.check("#IFDEF A\n" + global_file + "\n#ENDIF\n" + mapping, "semantic.check_map.global_override", "MAG 2", False, "warning")
        self.check("#IFDEF A\n" + global_file + "\n#ELSE\n" + mapping + "\n#ENDIF")
        self.check("#ENCRYPT\n" + global_file + "\n#ENDCRYPT\n" + mapping, "semantic.check_map.global_override", "MAG 2")
        self.check("DMACRO unused {\n" + global_file + "\n}\n" + mapping)
        self.check(global_file + "\n" + mapping.replace("LIBNAME/out", "LIBNAME/OUT"))
        self.check(global_file + "\n" + M + 'B "LIBNAME/out"')
        self.check(global_file + "\n" + OUT + 'LIBNAME Library\n' + OUT + "PRECISION 2\n" + G + "2")
        for head, a, b in ((OUT, "One", "Two"), (OUT + "LIBNAME ", "One", "Two"), (OUT + "PRECISION ", "2", "4")):
            self.check(head + a + "\n" + head + b, "semantic.results.duplicate", head + b)
            self.check("#IFDEF A\n" + head + a + "\n#ELSE\n" + head + b + "\n#ENDIF")

    def test_fields_span_the_source_and_do_not_consume_the_next_definition(self):
        src = (D + 'out/Mixed.db BY\nEXCEPTION CELL SPACE\nEXIT NONEMPTY MAG (2 * 3)\n' +
               S + 'path_negative\n1 RDB "MiX"\n' + G + 'X 2\nY (3 + 1)\n' +
               M + 'Check.2:0.8V__1.1V GDSII 19 3 out/Item.db TEXTTAG MAGX PREFIX "MAGY"\n'
               'APPEND "end" LAYERNAME AREF USER MERGED PROPERTIES INDEX NOVIEW MAXIMUM RESULTS ALL\n'
               'MAG 2 AREF MAGY 1 2 3 MAXIMUM PITCH 4 SUBSTITUTE 0 0 2 2\n'
               'MAGX = COPY Track')
        tree, _ = self.trees(src)
        db, sev, mag, mapping, last = tree.statements
        self.assertEqual(db.arguments[0].value, "out/Mixed.db")
        self.assertEqual([x.kind for x in db.arguments[1:]], ["BY EXCEPTION", "CELL SPACE", "EXIT NONEMPTY", "MAG"])
        self.assertEqual(sev.arguments[0].name, "PATH_NEGATIVE")
        self.assertEqual(sev.arguments[2].arguments[0].value, "MiX")
        self.assertEqual([x.kind for x in mag.arguments], ["X", "Y"])
        self.assertEqual(mapping.arguments[0].value, "Check.2:0.8V__1.1V")
        self.assertEqual(mapping.arguments[4].value, "out/Item.db")
        self.assertEqual([(x.kind, x.arguments[0].value) for x in mapping.arguments[5:9]],
                         [("TEXTTAG", "MAGX"), ("PREFIX", "MAGY"), ("APPEND", "end"), ("LAYERNAME", "AREF")])
        self.assertEqual(last.name, "MAGX")
        for node, expected in ((db.arguments[1], "BY\nEXCEPTION"), (mag.arguments[1], "Y (3 + 1)"),
                               (mapping.arguments[0], "Check.2:0.8V__1.1V"), (mapping.arguments[5], "TEXTTAG MAGX")):
            self.assertEqual(src[node.start_offset:node.end_offset], expected)

    def test_exception_boundaries_and_path_controls(self):
        forbidden = {"PATH_NONORIENTABLE": {4}, "PATH_ENDSEGMENT_SHORT": {3, 4}, "PATH_ACUTE": {5, 6}, "PATH_NEGATIVE": {0, 3}}
        for name, blocked in forbidden.items():
            for i in range(5 if name in {"PATH_NONORIENTABLE", "PATH_ENDSEGMENT_SHORT"} else 7):
                line = S + name + " " + str(i)
                for first, second in ((P, line), (line, P)):
                    with self.subTest(name=name, level=i, order=first==P):
                        self.check(BASE + first + "\n" + second, CONFLICT if i in blocked else None, second)
        self.check(BASE + P + "\nVARIABLE lev 2\n" + S + "PATH_NEGATIVE (lev + 1)", CONFLICT,
                   S + "PATH_NEGATIVE (lev + 1)")
        self.check(BASE + "LAYOUT MULTIGON LAYER Track\n" + S + "PATH_NEGATIVE 3")
        self.check(S + "no_such_exception 1", EX + "unknown_name", "no_such_exception")
        self.check(S + "MAGNIFICATION AUTO 2")
        self.check(S + "LAYER_OVER_BUMP 7")
        self.check(S + "LAYER_OVER_BUMP 8", EX + "level", "8")
        self.check(S + "PATH_WIDTH_ZERO 4")
        self.check(S + "PATH_WIDTH_ZERO 3", EX + "level", "3")
        self.check(S + "LAYER_BUMP_DUPLICATE 2", EX + "level", "2")
        self.check(S + "LAYER_BUMP_DUPLICATE 3", EX + "level", "3")
        self.check(S + "PATH_CIRCULAR 9", EX + "level", "9")
        self.check(S + "PATH_CIRCULAR -1", EX + "level", "-1")
        self.check(S + "PATH_CIRCULAR 0.5", EX + "level", "0.5")

    def test_rdb_dependency_guards_and_duplicates(self):
        active, use = D + 'MiX.rdb', S + 'path_degenerate 0 RDB "label"'
        self.check(use, EX + "missing_rdb", 'RDB "label"')
        self.check(active + "\n" + use)
        self.check(use + "\n" + active)
        self.check("#IFDEF Flag\n" + active + "\n#ELSE\n" + use + "\n#ENDIF",
                   EX + "missing_rdb", 'RDB "label"')
        self.check("#IFDEF Flag\n" + active + "\n#ENDIF\n" + use, EX + "missing_rdb", 'RDB "label"', False, "warning")
        self.check("#IFDEF Flag\n" + active + "\n#ELSE\n" + active + "\n#ENDIF\n" + use)
        self.check("#ENCRYPT\n" + active + "\n#ENDCRYPT\n" + use)
        self.check("DMACRO uncalled {\n" + active + "\n}\n" + use, EX + "missing_rdb", 'RDB "label"')
        first, second = S + "PATH_ACUTE 1", S + "path_acute 2"
        self.check(first + "\n" + second, EX + "duplicate", second)
        self.check("#IFDEF Flag\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        self.check("#IFDEF Flag\n" + first + "\n#ENDIF\n" + second, EX + "duplicate", second, False, "warning")
        self.check(active + "\n" + S + "PATH_ACUTE 4 RDB", EX + "rdb_level", "RDB")
        self.check(D + '""', EX + "filename", '""')
        self.check(D + 'one TOP SPACE CELL SPACE', EX + "option", "CELL SPACE")
        self.check(D + 'one MAG 0', EX + "magnification", "0")

    def test_magnification_keywords_not_names(self):
        for short in ("X 1", "Y 1", "X 2 Y 2", "X 2 Y 3"):
            line = G + short
            self.check(BASE + P + "\n" + line, CONFLICT, line)
            self.check(BASE + line + "\n" + P, CONFLICT, P)
            self.check(BASE + "#IFDEF On\n" + P + "\n#ELSE\n" + line + "\n#ENDIF")
        self.check(BASE + P + "\n" + G + "(1 + 2) PLACE")
        self.check(BASE + P + "\n" + M + 'MAGX "MAGY" TEXTTAG MAGX AREF MAGY 2 4')
        for key in ("MAGX 1", "MAGY 1", "MAGX 2 MAGY 2"):
            line = M + "R Out.db " + key
            self.check(BASE + P + "\n" + line, CONFLICT, line)
            self.check(BASE + line + "\n" + P, CONFLICT, P)
        self.check(BASE + P + "\n" + M + 'R "MAGX" MAG 3')
        for row in (G + "X 2 PLACE", G + "Y 1 Y 3", M + "R fn MAGY 1 AUTOREF", M + "R fn AREF C 1 2 MAGX 1"):
            site = "Y 3" if row.endswith("Y 3") else row
            self.check(row, "semantic.directive.invalid_value", site)
        self.check(M + "R MAGY 1", "semantic.check_map.filename", M + "R MAGY 1")
        self.check("VARIABLE widthVal 2\n" + G + "(widthVal - 2)", "semantic.directive.invalid_value", "(widthVal - 2)")
        self.check(G + "1\n" + G + "2", "semantic.results.duplicate", G + "2")
        self.check("#IFDEF A\n" + G + "1\n#ELSE\n" + G + "2\n#ENDIF")

    def test_only_inheriting_arrays_conflict_with_global_axes(self):
        direction, array = G + "X 1", M + "K Out.db AUTOREF"
        for a, b in ((direction, array), (array, direction)):
            self.check(a + "\n" + b, "semantic.results.array_magnification", b)
        self.check("#IFDEF Flag\n" + direction + "\n#ELSE\n" + array + "\n#ENDIF")
        self.check(direction + "\n" + M + "K Out.db MAG 2 AUTOREF")
        self.check(G + "2 PLACE\n" + array)

    def test_compact_filenames_and_signed_array_coordinates(self):
        for filename in ("MAGX/Cell.db", "GDSII/Cell.db", "12.File", "12/Cell", "./Report"):
            src = BASE + P + "\n" + M + "Some " + filename + " MAG (1 + 1)"
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[-1].arguments[1].value, filename)
            self.check(src)
        src = M + "R out AREF Unit 2 4 SUBSTITUTE -2 -1 1 4"
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements[0].arguments[-1].arguments), 4)
        self.check(src)
        for tail, site in (("0 4", "0"), ("2 0", "0"), ("2 4 0", "0"), ("2 4 1.5", "1.5")):
            self.check(M + "R out AREF Unit " + tail, "semantic.directive.invalid_value", site)

    def test_required_values_do_not_take_next_statement(self):
        for row in (S + "PATH_ACUTE", D + "fn MAG", G + "X", M + "K fn MAGY"):
            src = row + "\nGood = COPY Existing"
            tree, ds = parse_with_diagnostics(src)
            self.assertTrue(ds)
            self.assertIsInstance(tree.statements[0], ast.ErrorNode)
            self.assertEqual(tree.statements[-1].name, "GOOD")
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(json.loads(self.native(src, "--ast")), json.loads(json.dumps(tree.to_dict(False))))

    def test_local_controls_have_typed_fields_without_providing_global_facts(self):
        rows = [S + "PATH_ACUTE 2", D + "list.db", G + "X 1", M + "R Other MAGX 1"]
        for start in ("RuleA {", "DMACRO Body {"):
            src = BASE + start + "\n" + "\n".join(rows) + "\nCOPY Track\n}\n" + S + "PATH_ANGLED 0 RDB"
            tree, _ = self.trees(src)
            self.assertTrue(all(isinstance(f, ast.AstNode) for n in tree.statements[1].body[:4] for f in n.arguments))
            self.check(src, EX + "missing_rdb", "RDB")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceResultControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        cls.pages = {row["title"].upper(): (root / row["href"].replace(chr(92), "/")).read_text(encoding="utf-8")
                     for row in dictionary_leaves(toc) if row["title"].upper() in {s.strip() for s in (S,D,G,M)}}

    def test_global_results_examples_match_original_roles_and_ranges(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        topics = {OUT.strip(), OUT + "LIBNAME"}
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        seen = 0
        for row in dictionary_leaves(toc):
            topic = row["title"].upper()
            if topic not in topics:
                continue
            blocks = ExampleBlocks()
            blocks.feed((root / row["href"].replace(chr(92), "/")).read_text(encoding="utf-8"))
            for index in DECKS[topic]:
                src = "".join(blocks.blocks[index-1]).replace("\xa0", " ")
                with self.subTest(topic=topic, example=index):
                    tree, _ = self.trees(src)
                    node, = (n for n in tree.walk() if isinstance(n, ast.Directive) and " ".join(n.keywords) == topic)
                    m = re.search(r"(?im)^[ \t]*(" + r"[ \t]+".join(topic.split()) + r")[ \t]+([^\r\n]+)", src)
                    end = m.start(2) + len(m[2].partition("//")[0].rstrip())
                    words = iter(re.compile(r'"[^"]*"|\S+').finditer(src, m.start(2), end))
                    def literal(field, word):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual((field.value, field.start_offset, field.end_offset),
                                         (word[0].strip('"'), word.start(), word.end()))
                    literal(node.arguments[0], next(words))
                    for field in node.arguments[1:]:
                        w = next(words)
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.start_offset), (w[0].upper(), w.start()))
                        last = w
                        if w[0].upper() in {"APPEND", "PREFIX"}:
                            value, = field.arguments
                            last = next(words)
                            literal(value, last)
                        else:
                            self.assertFalse(field.arguments)
                        self.assertEqual(field.end_offset, last.end())
                    self.assertIsNone(next(words, None))
                    self.assertEqual((node.start_offset, node.end_offset), (m.start(1), end))
                    if index in VALIDATE[topic]:
                        self.check(src)
                    seen += 1
        self.assertEqual(seen, 6)

    def test_every_exception_level_and_rdb_combination(self):
        table = Tables()
        table.feed(self.pages[S.strip()])
        domains = {}
        for row in table.rows:
            text = " ".join(" ".join(row).split())
            m = re.match(r"Exception Name:\s*(.*?)\s+Layout Systems?\s*:", text, re.I)
            if m is None:
                continue
            # Some entries number severities with periods instead of colons.
            labels = re.findall(r"(?<![\w.])(\d+)\s*[:.]\s*(?=(\w*))", text.split("Backward:")[0])
            levels = {int(value) for value, start in labels if start != "Reserved"}
            allow = re.search(r"\bRDB support(?:ed)? for (?:all )?severit(?:y|ies)\s+([^.]*)", text, re.I)
            reporting = set(map(int, re.findall(r"\d+", allow[1]))) if allow else set()
            if allow and "except" in allow[1].lower():
                reporting = levels - reporting
            domains[m[1]] = levels, reporting
        self.assertEqual(len(domains), 84)
        self.assertEqual(set(domains), set(LEVELS))
        for value in range(-1, 10):
            for report in (False, True):
                source = D + '"out"\nLAYOUT PATH WIDTH MULTIPLE 2\nLAYOUT PATH EXTENSION MULTIPLE 2\n'
                want = []
                for name, (levels, eligible) in domains.items():
                    line = S + name + " "
                    site = len(source) + len(line)
                    line += str(value)
                    if value not in levels:
                        want.append((EX + "level", "error", site, site + len(str(value))))
                    elif report and value not in eligible:
                        off = len(source) + len(line) + 1
                        want.append((EX + "rdb_level", "error", off, off + 3))
                    source += line + (" RDB" if report else "") + "\n"
                with self.subTest(value=value, report=report):
                    self.check_diagnostics(source, want)

    def test_worked_fields_derived_from_source(self):
        rows = re.compile(r"(?im)^[ \t]*(LAYOUT[ \t]+INPUT[ \t]+EXCEPTION[ \t]+(?:RDB|SEVERITY)|"
                          r"DRC[ \t]+(?:MAGNIFY[ \t]+RESULTS|CHECK[ \t]+MAP))\b([^\r\n]*)")
        cases = marked = 0
        for topic, page in self.pages.items():
            blocks = ExampleBlocks()
            blocks.feed(page)
            for index in (*DECKS[topic], *((3,) if topic == M.strip() else ())):
                src = "".join(blocks.blocks[index-1]).replace("\xa0", " ")
                fragment = topic == M.strip() and index == 3
                if fragment:
                    src = rows.search(src)[0]
                tree, _ = self.trees(src)
                actual = [n for n in tree.walk() if isinstance(n, ast.Directive) and " ".join(n.keywords) in self.pages]
                for m, node in zip(rows.finditer(src), actual, strict=True):
                    op = " ".join(m[1].upper().split())
                    self.assertEqual(" ".join(node.keywords), op)
                    end = m.start(2) + len(m[2].partition("//")[0].rstrip())
                    tok = list(re.compile(r'"[^"]*"|\S+').finditer(src, m.start(2), end))
                    def atom(i, role):
                        w = tok[i]
                        val = float(w[0]) if role == "number" else w[0].upper() if role == "name" else w[0].strip('"')
                        return role, w.span(), val
                    def option(i, tail, *values):
                        return "option", (tok[i].start(), tok[tail].end()), " ".join(tok[i][0].upper().split()), values
                    def observed(f):
                        site = (f.start_offset, f.end_offset)
                        if isinstance(f, ast.GeometryOption):
                            return "option", site, f.kind, tuple(map(observed, f.arguments))
                        if isinstance(f, ast.LayerRef):
                            return "name", site, f.name
                        return "number" if isinstance(f, ast.NumberLiteral) else "literal", site, f.value
                    if op == S.strip():
                        want = [atom(0, "name"), atom(1, "number")]
                        if len(tok) > 2:
                            label = [atom(3, "literal")] if len(tok) == 4 else []
                            want.append(option(2, -1, *label))
                    elif op == D.strip():
                        want = [atom(0, "literal")]
                    elif op == G.strip():
                        want = [atom(0, "number")] + ([option(1, 1)] if len(tok) == 2 else [])
                    else:
                        want = [atom(0, "literal")]
                        if fragment:
                            want += [atom(1, "number"), option(2, -1, atom(3, "literal"),
                                                               *(atom(i, "number") for i in range(4, len(tok))))]
                        else:
                            want.append(option(1, 1))
                            if tok[2][0].isdigit():
                                want.append(atom(2, "number"))
                            want.append(atom(-4, "literal"))
                            want.append(("option", (tok[-3].start(), tok[-1].end()), " ".join(w[0].upper() for w in tok[-3:]), ()))
                    self.assertEqual((node.start_offset, node.end_offset), (m.start(1), end))
                    self.assertEqual(list(map(observed, node.arguments)), want)
                    marked += 1
                if topic == M.strip() and not fragment:
                    assigned = set(re.findall(r"(?i)\b(\w+)\s*=", src))
                    layers = set(re.findall(r"(?i)\bcopy\s+(\w+)", src)) - assigned
                    for m in re.finditer(r"(?i)=\s*(\w+)\s+and\s+(\w+)", src):
                        layers.update(m.groups())
                    self.assertTrue(layers)
                    src = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(sorted(layers), 1)) + src
                self.check(src)
                cases += 1
        self.assertEqual((cases, marked), (9, 13))
