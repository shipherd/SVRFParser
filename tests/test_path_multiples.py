import json
import operator
import os
from fractions import Fraction
from itertools import product
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import ast, parse_with_diagnostics, validate_svrf
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_worked import PATH_MULTIPLE_EXAMPLES, reference_pages


KINDS = ("WIDTH", "EXTENSION")
MISSING = "semantic.layout_exception.missing_multiple"
DUP = "semantic.layout_input.duplicate"
BAD = "semantic.directive.invalid_value"


def decl(k, value):
    return f"LAYOUT PATH {k} MULTIPLE {value}"


def severity(k, tail="4"):
    return f"LAYOUT INPUT EXCEPTION SEVERITY PATH_{k}_MULTIPLE {tail}"


def guarded(guards, text):
    return "\n".join([*guards, text, *(["#ENDIF"] * len(guards))])


class PathMultiples(CrossParserChecks):
    def test_exact_numeric_values(self):
        # Dyadic inputs keep this oracle independent of binary floating-point rounding.
        values = ("-4", "-1", "0", ".5", "1", "2", "4", "8")
        ops = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv,
               "MIN": min, "MAX": max}
        cases = []
        for k, (op, calc), a, b, names in product(KINDS, ops.items(), values, values, (False, True)):
            if op == "/" and b == "0":
                continue
            n = calc(Fraction(a), Fraction(b))
            x, y = ("DbX", "DbY") if names else (a, b)
            expr = f"{op}({x}, {y})" if op in ("MIN", "MAX") else f"({x} {op} {y})"
            src = (f"VARIABLE DbX {a}\nVARIABLE DbY {b}\n" if names else "") + decl(k, expr)
            want = [] if not names and n > 0 and n.denominator == 1 else [(BAD, "error", len(src) - len(expr), len(src))]
            cases.append((src, want))
        self.assertEqual((len(cases), sum(not w for _, w in cases)), (1504, 324))
        check_matrix(self, cases, strict=True)

    def test_numeric_field_and_recovery(self):
        for k in KINDS:
            head = decl(k, "").rstrip()
            for expr, typ in (("2", ast.NumberLiteral), ("(+6 / 2)", ast.BinaryOp),
                              ("Max(step, 2)", ast.FuncCall), ("step", ast.LayerRef)):
                src = "VARIABLE step 2\r\n" + "\n".join(head.lower().split()) + "\n" + expr
                tree, _ = self.trees(src)
                node = tree.statements[-1]
                val, = node.arguments
                self.assertEqual(node.keywords, head.split())
                self.assertIsInstance(val, typ)
                self.assertEqual((val.start_offset, val.end_offset), (src.rindex(expr), len(src)))
                self.check(src, BAD if "step" in expr else None, expr)
            for value in ("0", "-3", "1.25", "(5 / 2)", "(3 - 3)", "MIN(0, 2)"):
                self.check(decl(k, value), BAD, value)
            self.check("VARIABLE Step .5\n" + decl(k, "Step"), BAD, "Step")
            self.check(decl(k, "UnitCount"), BAD, "UnitCount")
            src = decl(k, "UnitCount") + "\nVARIABLE UnitCount 3"
            i = src.index("UnitCount")
            self.check_diagnostics(src, [(BAD, "error", i, i + len("UnitCount"))])
            for tail in ('"2"', "2 3", "2 Extra"):
                src = decl(k, tail) + "\nNext = COPY 1"
                self.check(src, "validation.parse_error", tail.split()[-1])
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast"))["statements"][-1], tree.statements[-1].to_dict(False))
            for nxt in ('INCLUDE "Separate"', "Next = COPY 1", "Check { COPY 1 }"):
                src = head + "\n" + nxt
                tree, _ = self.trees(src)
                self.assertEqual((len(tree.statements), tree.statements[0].arguments), (2, []))
                self.check(src, "semantic.directive.missing_argument", head)
            for nxt in ("2 + 3", "Wire OR Other", 'LAYOUT PATH "Width"'):
                tree, _ = self.trees(decl(k, "2") + "\n" + nxt)
                self.assertEqual(len(tree.statements), 2)

    def test_companions_and_duplicates(self):
        # Explicit truth sets, independent of the parser's branch analysis.
        all_worlds = {0, 1, 2, 3}
        arms = (((), all_worlds), (("#IFDEF F",), {1, 3}), (("#IFNDEF F",), {0, 2}),
                (("#IFDEF G",), {2, 3}), (("#IFNDEF G",), {0, 1}), (("#IFDEF F", "#IFDEF G"), {3}))
        choices = ((), *((a,) for a in arms), (arms[1], arms[2]), (arms[3], arms[4]))
        for strict in (False, True):
            cases = []
            for k, (guards, worlds), supply, late in product(KINDS, arms, choices, (False, True)):
                other = KINDS[1] if k == KINDS[0] else KINDS[0]
                donors = [decl(other, "3"), *(guarded(g, decl(k, "2")) for g, _ in supply)]
                use = guarded(guards, severity(k))
                src = "\n".join([use, *donors] if late else [*donors, use])
                available = set().union(*(w for _, w in supply))
                name = f"PATH_{k}_MULTIPLE"
                i = src.index(name)
                level = "error" if strict or not worlds & available else "warning"
                cases.append((src, [] if worlds <= available else [(MISSING, level, i, i + len(name))]))
            for k, (ga, a), (gb, b) in product(KINDS, arms, arms):
                second = decl(k, "3")
                src = guarded(ga, decl(k, "2")) + "\n" + guarded(gb, second)
                i = src.index(second)
                level = "error" if strict or b <= a else "warning"
                cases.append((src, [(DUP, level, i, i + len(second))] if a & b else []))
            self.assertEqual(len(cases), 288)
            check_matrix(self, cases, strict=strict)

    def test_severity_and_rdb_are_independent(self):
        for k in KINDS:
            name = f"PATH_{k}_MULTIPLE"
            for level in range(5):
                self.check(severity(k, str(level)), MISSING, name)
                self.check(severity(k, str(level)) + "\n" + decl(k, "4"))
            src = severity(k, "2 RDB")
            i = src.index(name)
            self.check_diagnostics(src, [(MISSING, "error", i, i + len(name)),
                                         ("semantic.layout_exception.missing_rdb", "error", src.index("RDB"), len(src))])
            self.check(src + '\nLAYOUT INPUT EXCEPTION RDB "Catalogue"\n' + decl(k, "1"))
            self.check(decl(k, "1") + '\nLAYOUT INPUT EXCEPTION RDB "Catalogue"\n' + severity(k, "4 RDB"),
                       "semantic.layout_exception.rdb_level", "RDB")
        self.check("LAYOUT INPUT EXCEPTION SEVERITY PATH_WIDTH_ODD 1")
        self.check("LAYOUT INPUT EXCEPTION SEVERITY PATH_EXTENSION 0")

    def test_include_and_plaintext_origin(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            child, top = root / "part.15a", root / "deck"
            text = "#DECRYPT\r\n" + severity("WIDTH") + "\r\n" + severity("EXTENSION") + "\r\n#ENDCRYPT\r\n"
            child.write_bytes(text.encode())
            top.write_bytes(('INCLUDE "part.15a"\n' + decl("EXTENSION", "5")).encode())
            name = "PATH_WIDTH_MULTIPLE"
            want = [(MISSING, child.name, text.index(name), text.index(name) + len(name))]
            ds = validate_svrf(top.read_text(), filename=str(top), run_directory=root, strict=True).diagnostics
            self.assertEqual([(d.code, Path(d.filename).name, d.start_offset, d.end_offset) for d in ds], want)
            if exe := os.getenv("SVRF_NATIVE_EXE"):
                q = subprocess.run([exe, "--strict", "--validate", "--diagnostics", "--origins", "--run-directory",
                                    str(root), str(top)], capture_output=True, timeout=25)
                self.assertEqual(q.returncode, 1)
                self.assertEqual([(d["code"], Path(d["filename"]).name, d["start_offset"], d["end_offset"])
                                  for d in json.loads(q.stdout)], want)

    @unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
    def test_complete_manual_examples(self):
        count = 0
        for title, blocks in reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"])):
            for i in PATH_MULTIPLE_EXAMPLES.get(title, ()):
                src = blocks[i - 1]
                tree, _ = self.trees(src)
                self.check(src)
                node, use = tree.statements[-2:]
                val, = node.arguments
                name, level = use.arguments
                k = title.split()[2]
                m = re.search(rf"(?im)^LAYOUT PATH {k} MULTIPLE\s+(\d+)", src)
                s = re.search(rf"(?im)^LAYOUT INPUT EXCEPTION SEVERITY\s+(PATH_{k}_MULTIPLE)\s+(\d+)", src)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((val.value, val.start_offset, val.end_offset), (int(m[1]), *m.span(1)))
                self.assertEqual((name.name, name.start_offset, name.end_offset), (s[1].upper(), *s.span(1)))
                self.assertEqual((level.value, level.start_offset, level.end_offset), (int(s[2]), *s.span(2)))
                count += 1
        self.assertEqual(count, 2)
