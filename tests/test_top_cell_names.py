import json
import os
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import ast, parse_with_diagnostics, validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import TOP_CELL_EXAMPLES, reference_pages


LAYOUT, SECOND, SOURCE = "LAYOUT PRIMARY", "LAYOUT PRIMARY2", "SOURCE PRIMARY"
BAD = "semantic.input.top_cell_variable"
DUP = "semantic.source_input.duplicate"
DUAL = 'LAYOUT PATH2 "Db"\nLAYOUT SYSTEM2 GDSII\nLAYOUT PRIMARY2 "Base"\n'
WORLDS = {0, 1, 2, 3}
USES = (("", WORLDS), ("#IFDEF F", {1, 3}), ("#IFNDEF F", {0, 2}), ("#IFDEF G", {2, 3}))
VALUES = (None, '"Good"', '"Two Words"', "7", '"One" "Two"', "ENVIRONMENT")


def bind(rhs):
    return "VARIABLE Pick " + rhs if rhs is not None else ""


def use(head, guard=""):
    text = head + " pIcK"
    return guard + "\n" + text + "\n#ENDIF" if guard else text


def invalid(head, rhs):
    return rhs in ("7", '"One" "Two"') or head != SOURCE and rhs == '"Two Words"'


def expected(src, bad, active, strict):
    if not bad:
        return []
    i = src.index("pIcK")
    return [(BAD, "error" if strict or bad == active else "warning", i, i+4)]


class TopCellNames(CrossParserChecks):
    def test_source_shape_and_recovery(self):
        for field, node, value in (("MiXeD.1", ast.TraceName, "MiXeD.1"), ('"Cell A"', ast.StringLiteral, "Cell A"),
                                   ("123", ast.TraceName, "123"), ("$External", ast.TraceName, "$External")):
            src = "source\r\nprimary\n" + field + "\nNext = COPY 1"
            t, _ = self.trees(src)
            first, second = t.statements
            x, = first.arguments
            self.assertEqual(first.keywords, SOURCE.split())
            self.assertIsInstance(x, node)
            self.assertEqual(x.name if node is ast.TraceName else x.value, value)
            self.assertEqual((x.start_offset, x.end_offset), (src.index(field), src.index(field)+len(field)))
            self.assertEqual(second.name, "NEXT")
            self.check(src)
        for tail in ("", "\nLAYER Next 1"):
            t, _ = self.trees(SOURCE + tail)
            self.assertEqual(t.statements[0].arguments, [])
            self.check(SOURCE + tail)
        self.check(SOURCE+'\n'+SOURCE+' "Top"', DUP, SOURCE+' "Top"')
        self.check('#IFDEF F\n'+SOURCE+'\n#ELSE\n'+SOURCE+' "Top"\n#ENDIF')
        t, _ = self.trees(SOURCE+'\nINCLUDE "Names"')
        self.assertTrue(t.statements[0].arguments[0].embedded)
        t, _ = self.trees(SOURCE+' "Top"\nINCLUDE "Deck"')
        self.assertEqual(len(t.statements), 2)
        src = SOURCE+" A B\nNext = COPY 1"
        self.check(src, "validation.parse_error", "B")
        t, ds = parse_with_diagnostics(src)
        self.assertTrue(ds)
        self.assertEqual(t.statements[-1].name, "NEXT")

    def test_variable_shapes_and_order(self):
        for h in (LAYOUT, SECOND, SOURCE):
            base = DUAL if h == SECOND else ""
            for rhs in ('"With Space"', '"With\tTab"', '""', '"One" "Two"', '"1" 2', "7", "(2 + 3)", "MAX(1, 5)"):
                invalid_value = rhs not in ('"With Space"', '"With\tTab"', '""') or h != SOURCE
                self.check(base + bind(rhs) + "\n" + use(h), BAD if invalid_value else None, "pIcK")
            for rhs in ('"Good"', '"*Cell"', '"42"', "ENVIRONMENT"):
                self.check(base + bind(rhs) + "\n" + use(h))
            self.check(base + bind("7") + "\n" + h + ' "Pick"')
            self.check(base + use(h) + "\n" + bind("7"))
            self.check(base + h + " Unbound")
            self.check(base + "VARIABLE Old 7\nVARIABLE Mid Old\n" + bind("Mid") + "\n" + use(h), BAD, "pIcK")
        self.check('VARIABLE Name "Two Words"\nLAYOUT PRIMARY "Two Words"')

    def test_preprocessor_matrix(self):
        for strict in (False, True):
            cases = []
            for h, yes, no, (guard, active) in product((LAYOUT, SECOND, SOURCE), VALUES, VALUES, USES):
                choices = "#IFDEF F\n"+bind(yes)+"\n#ELSE\n"+bind(no)+"\n#ENDIF\n"
                src = (DUAL if h == SECOND else "") + choices + use(h, guard)
                bad = {w for w in active if invalid(h, yes if w & 1 else no)}
                cases.append((src, expected(src, bad, active, strict)))
            self.assertEqual(len(cases), 432)
            check_matrix(self, cases, strict=strict)

    def test_runtime_shadow_matrix(self):
        for strict in (False, True):
            cases = []
            for h, outer, yes, no, formal in product((LAYOUT, SOURCE), VALUES[:4], VALUES[:4], VALUES[:4], (False, True)):
                src = (bind(outer) + "\nDMACRO Probe Flag" + (" Pick" if formal else "") + " {\nIF (Flag) {\n"
                       + bind(yes) + "\n} ELSE {\n" + bind(no) + "\n}\n" + use(h) + "\n}")
                inherited = None if formal else outer
                bad = {w for w, local in enumerate((no, yes)) if invalid(h, inherited if local is None else local)}
                # A macro parameter is an opaque value. Do not redeclare it in the same body.
                if formal and (yes or no):
                    continue
                cases.append((src, expected(src, bad, {0, 1}, strict)))
            self.assertEqual(len(cases), 136)
            check_matrix(self, cases, strict=strict)
        src = ('DMACRO Probe F G {\nIF (F) {\nVARIABLE Name 7\n} ELSE IF (G) {\n'
               'VARIABLE Name "Two Words"\n} ELSE {\nLAYOUT PRIMARY Name\n}\nLAYOUT PRIMARY Name\n}')
        self.check(src, BAD, "Name", strict=False, severity="warning")
        self.check(src, BAD, "Name")
        self.check('DMACRO Probe {\nVARIABLE Pick 7\n}\nLAYOUT PRIMARY Pick')
        self.check(bind("7")+'\nDMACRO Probe {\n#IFDEF F\n'+bind('"Good"')+'\n#ENDIF\n'
                   +use(LAYOUT, "#IFDEF F")+'\n}')

    def test_expanded_order_and_origin(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            decl, child, top = (root / n for n in ("Defs.13a", "Uses", "Input"))
            decl.write_bytes(('//'+('padding '*50)+'\r\n'+bind('"Two Words"')+'\r\n').encode())
            data = '#DECRYPT\r\nLAYOUT PRIMARY pIcK\r\n#ENDCRYPT\r\n'
            child.write_bytes(data.encode())
            for first in (True, False):
                sequence = (decl, child) if first else (child, decl)
                src = "".join('INCLUDE "'+p.name+'"\r\n' for p in sequence)
                top.write_bytes(src.encode())
                i = data.index("pIcK")
                want = [(BAD, child.name, i, i+4)] if first else []
                result = validate_svrf(src, filename=str(top), run_directory=root, strict=True)
                self.assertEqual([(d.code, Path(d.filename).name,d.start_offset,d.end_offset) for d in result.diagnostics], want)
                if exe := os.getenv("SVRF_NATIVE_EXE"):
                    q = subprocess.run([exe, "--strict", "--validate", "--diagnostics", "--origins",
                                        "--run-directory", str(root), str(top)], capture_output=True, timeout=25)
                    self.assertEqual(q.returncode, int(first))
                    self.assertEqual([(d["code"],Path(d["filename"]).name,d["start_offset"],d["end_offset"])
                                      for d in json.loads(q.stdout)], want)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_source_primary_worked_example(self):
        count = 0
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            for i in TOP_CELL_EXAMPLES.get(title, ()):
                src = blocks[i-1]
                t, _ = self.trees(src)
                self.check(src)
                n, = (n for n in t.statements if tuple(n.keywords) == ("SOURCE", "PRIMARY"))
                name, = n.arguments
                m = re.search(r'(?im)^SOURCE\s+PRIMARY\s+("([^"]+)")', src)
                self.assertIsInstance(name, ast.StringLiteral)
                self.assertEqual((name.value, name.start_offset, name.end_offset), (m[2], *m.span(1)))
                count += 1
        self.assertEqual(count, 1)
