import json
import os
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import ast, validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import DUAL_INPUT_EXAMPLES, reference_pages


P = "LAYOUT PLACEMENT MULTIPLE"
S = "LAYOUT SYSTEM2"
N = "LAYOUT PRIMARY2"
D = "LAYOUT PATH2"
B = "LAYOUT BUMP2"
DUAL = D + ' "Base"\n' + N + ' "Top"\n' + S + " GDSII"
PREFIX = "semantic.layout_input."
CONFLICT = PREFIX + "placement_magnification"
BAD = "semantic.directive.invalid_value"
ALL = {0, 1, 2, 3}
ARMS = (("", ALL), ("#IFDEF F", {1, 3}), ("#IFNDEF F", {0, 2}), ("#IFDEF G", {2, 3}))


def wrap(arm, text):
    return arm + "\n" + text + "\n#ENDIF" if arm else text


def finding(src, site, code, level="error"):
    i = src.index(site)
    return code, level, i, i + len(site)


class DualLayout(CrossParserChecks):
    def test_file_ownership_and_formats(self):
        src = ('layout\npath2 StdIn BUMP -2 MAGX 2 MAGY 3\n'
               '"MiX.13a" PREC 2 5 MAG AUTO GOLDEN\nLAYOUT PRIMARY2 "*Core"\nLAYOUT SYSTEM2 OA "22.60"')
        tree, _ = self.trees(src)
        self.check(src)
        paths, primary, system = tree.statements
        one, two = paths.arguments
        self.assertEqual(paths.keywords, D.split())
        self.assertEqual((one.path.name, two.path.value, primary.arguments[0].value), ("StdIn", "MiX.13a", "*Core"))
        self.assertEqual([[v.kind for v in f.options] for f in (one, two)], [["BUMP","MAGX","MAGY"],["PREC","MAG AUTO","GOLDEN"]])
        self.assertEqual([v.value for v in two.options[0].arguments], [2, 5])
        self.assertEqual((two.start_offset,two.end_offset), (src.index('"MiX.13a"'), src.index("\nLAYOUT PRIMARY2")))
        self.assertEqual((system.keywords, system.arguments), (S.split(), ["OA", "22.60"]))
        for fmt in ("GDS", "GDS2", "GDSII", "OASIS", "OPENACCESS", "AUTO", "MFG", "LEFDEF", 'OA\n"22.43"', 'OA "22.50"'):
            self.check(D + ' "A" "B"\n' + N + " Top\n" + S + " " + fmt)
        for fmt, code, site in (("SPICE",BAD,"SPICE"),("CNET",BAD,"CNET"),("ASCII",BAD,"ASCII"),
                                ('OA "22.40"',BAD,'"22.40"'),("OA 22.60",BAD,"22.60"),
                                ('MFG "22.60"',"semantic.directive.argument_shape",'"22.60"')):
            self.check(DUAL.replace("GDSII", fmt), code, site)
        self.check(DUAL.replace('"Top"', "*Cell"), PREFIX + "wildcard", "*Cell")
        self.check(DUAL + '\nLAYOUT PATH2 "extra"')
        self.check(DUAL + "\n" + S + " OASIS", PREFIX + "duplicate", S + " OASIS")
        for head in (D, N):
            t, _ = self.trees(head + '\nINCLUDE "Names"')
            self.assertTrue(t.statements[0].arguments[0].embedded)
        t, _ = self.trees(D + ' "a"\nMAG = COPY 1')
        self.assertEqual(len(t.statements), 2)

    def test_integer_constants(self):
        for head, lead in ((P, ""), (B, DUAL + "\n")):
            for expr in ("1", "(4 / 2)", "MAX(3, 6)", "+2"):
                self.trees(lead + head + " " + expr)
                self.check(lead + head + " " + expr)
            for expr in ("0", "-1", "1.5", "(7 / 2)", "Count", "(Count + 2)"):
                self.check("VARIABLE Count 4\n" + lead + head + " " + expr, BAD, expr)
            self.check(lead + head + " (2 / 0)", "semantic.numeric.domain", "(2 / 0)")
            self.check(lead + head, "semantic.directive.missing_argument", head)
            self.check(lead + head + ' "3"', "validation.parse_error", '"3"')
            self.check(lead + head + " 1 Extra", "validation.parse_error", "Extra")
            self.check(lead + head + " 1\n" + head + " 2", PREFIX + "duplicate", head + " 2")
            self.check(lead + wrap("#IFDEF M", head + " 1\n#ELSE\n" + head + " 2"))
        self.check(P + " 2\nLAYOUT INPUT EXCEPTION SEVERITY PLACEMENT_MULTIPLE 1")
        self.check("LAYOUT INPUT EXCEPTION SEVERITY PLACEMENT_MULTIPLE 0")
        self.check("VARIABLE Scale 4\nLAYOUT MAGNIFY Scale")

    def test_placement_conflicts(self):
        variants = (("LAYOUT MAGNIFY 2", True), ("LAYOUT MAGNIFY AUTO", True),
                    ("LAYOUT MAGNIFY X 2", True), ("LAYOUT MAGNIFY 4 PLACE", True),
                    ("MAG 4", True), ("MAG AUTO", True), ("MAGX 2", False), ("MAGY 2", False), ("GOLDEN", False))
        for strict in (False, True):
            cases = []
            for (pg, pw), (mg, mw), (opt, conflict), backwards in product(ARMS, ARMS, variants, (False,True)):
                for path in (("",) if opt.startswith("LAYOUT") else ("LAYOUT PATH ", D + " ")):
                    component = path + ('"Db" ' if path else "") + opt
                    lines = [wrap(pg, P + " 4"), wrap(mg, component)]
                    src = DUAL + "\n" + "\n".join(reversed(lines) if backwards else lines)
                    level = "error" if strict or mw <= pw else "warning"
                    cases.append((src, [finding(src,opt,CONFLICT,level)] if conflict and mw & pw else []))
            self.assertEqual(len(cases), 448)
            check_matrix(self, cases, strict=strict)

    def test_dual_companions(self):
        roles = ((D, '"Db"'), (N, '"Top"'), (S, "GDSII"), (B, "8"))
        absent = ("", set())
        for strict in (False, True):
            cases = []
            for a, b, c, bump, backwards in product((absent,*ARMS), (absent,*ARMS), (absent,*ARMS),
                                                     (absent,ARMS[0]), (False,True)):
                arms = (a, b, c, bump)
                order = list(reversed(range(4))) if backwards else list(range(4))
                lines = [head + " " + arg for head,arg in roles]
                src = "LAYER Base 1\n" + "\n".join(wrap(arms[i][0],lines[i]) for i in order if arms[i][1])
                want, reported = [], {}
                for i in order:
                    worlds = arms[i][1]
                    for k, (head, _) in enumerate(roles[:3]):
                        available = arms[k][1]
                        if k == i or worlds <= available:
                            continue
                        complete = not worlds & available
                        already = reported.setdefault((k, complete), set())
                        if not worlds <= already:
                            level = "error" if strict or complete else "warning"
                            want.append(finding(src,lines[i],PREFIX + "missing_" + head.split()[1].lower(),level))
                            already.update(worlds)
                cases.append((src, sorted(want)))
            self.assertEqual(len(cases), 500)
            check_matrix(self, cases, strict=strict)

    def test_lefdef_inputs(self):
        for strict in (False, True):
            cases = []
            for second, (fg, fw), (ag, aw), (bg, bw) in product((False, True), ARMS, ARMS, ARMS):
                path, system = (D,S) if second else ("LAYOUT PATH","LAYOUT SYSTEM")
                rows = [wrap(fg, system + " LEFDEF" + ("\n#ELSE\n" + system + " GDSII" if fg and second else ""))]
                if second:
                    rows.extend((N + ' "Top"', 'LAYOUT PATH "Other1" "Other2"'))
                    # At least one PATH2 is required, even when both files are conditional.
                    if not ALL <= aw | bw:
                        continue
                rows += [wrap(ag, path + ' "Tech"'), wrap(bg, path + ' "Def"')]
                src = "\n".join(rows)
                want = []
                for site, present, other in (('"Tech"', aw, bw), ('"Def"', bw, aw)):
                    bad = (present & fw) - other
                    if bad:
                        level = "error" if strict or bad == present else "warning"
                        want.append(finding(src,site,PREFIX + "lefdef_paths",level))
                cases.append((src, sorted(want)))
            check_matrix(self, cases, strict=strict)
        self.check(DUAL + '\nLAYOUT SYSTEM LEFDEF\nLAYOUT PATH "Tech" "Def"\n' + D + ' "More" MAG 2')
        self.check(DUAL.replace('"Base"', '"Tech" "Def" MAGX 2').replace("GDSII","LEFDEF") + '\nLAYOUT PATH "A" MAGX 4',
                   PREFIX + "lefdef", "MAGX 2")
        self.check(DUAL.replace('"Base"', '"A" MAG AUTO') + "\nLAYOUT MAGNIFY 3 PLACE", PREFIX + "place", "MAG AUTO")
        self.check(DUAL.replace('"Base"', '"A" MAGX 2') + "\nLAYOUT MAGNIFY 3 PLACE")

    def test_independent_findings_in_one_deck(self):
        src = "\n".join((wrap("#IFDEF F", P + " 2"), D + ' "Tech" "Design" MAG 3',
                         N + ' "Top"', S + " LEFDEF",
                         "LAYOUT INPUT EXCEPTION SEVERITY PATH_WIDTH_MULTIPLE 4"))
        for strict in (False, True):
            self.check_diagnostics(src, [
                finding(src, "MAG 3", PREFIX + "lefdef"),
                finding(src, "MAG 3", CONFLICT, "error" if strict else "warning"),
                finding(src, "PATH_WIDTH_MULTIPLE", "semantic.layout_exception.missing_multiple"),
            ], strict)
        self.check(src.replace("MAG 3", "MAGX 3").replace("LEFDEF", "GDSII")
                   + "\nLAYOUT PATH WIDTH MULTIPLE 2")

    def test_include_and_protected_origin(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            child, top = root / "part.13a", root / "deck"
            data = '#DECRYPT\r\nLAYOUT PATH2 "Db" MAG AUTO\r\n#ENDCRYPT\r\n'
            child.write_bytes(data.encode())
            top.write_bytes(('INCLUDE "part.13a"\n' + N + ' "Top"\n' + S + ' GDSII\n' + P + ' 4').encode())
            i = data.index("MAG AUTO")
            want = [(CONFLICT,child.name,i,i+8)]
            ds = validate_svrf(top.read_text(), filename=str(top), run_directory=root, strict=True).diagnostics
            self.assertEqual([(d.code,Path(d.filename).name,d.start_offset,d.end_offset) for d in ds],want)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                q = subprocess.run([exe,"--strict","--validate","--diagnostics","--origins","--run-directory",
                                    str(root),str(top)], capture_output=True,timeout=25)
                self.assertEqual(q.returncode,1)
                self.assertEqual([(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"])
                                  for d in json.loads(q.stdout)],want)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_worked_examples(self):
        count = 0
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            for index in DUAL_INPUT_EXAMPLES.get(title, ()):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                rows = {tuple(n.keywords[:2]): n for n in tree.statements if isinstance(n, ast.Directive)}
                if title == S:
                    for head in (D,N,S,B):
                        node = rows[tuple(head.split())]
                        m = re.search(rf"(?im)^{head}[ \t]+(\"[^\"]+\"|\w+)", src)
                        value, = node.arguments
                        if head == S:
                            self.assertEqual(value, m[1].upper())
                            value = node.argument_site(0)
                        else:
                            if head == D:
                                self.assertFalse(value.options)
                                value = value.path
                            self.assertEqual(value.value, int(m[1]) if head == B else m[1][1:-1])
                        self.assertEqual((value.start_offset,value.end_offset), m.span(1))
                else:
                    m = re.search(rf"(?im)^{title}\s+(\d+)", src)
                    node = rows[tuple(title.split()[:2])]
                    val, = node.arguments
                    self.assertEqual((val.value,val.start_offset,val.end_offset), (int(m[1]),*m.span(1)))
                if title == B:
                    self.check_diagnostics(src,[(PREFIX+"missing_"+k,"error",node.start_offset,node.end_offset)
                                                for k in ("path2","primary2","system2")])
                else:
                    self.check(src)
                count += 1
        self.assertEqual(count, 3)
