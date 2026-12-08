"""Documented two-axis translation, operand order and statement ownership."""
import itertools
import json
import os
import subprocess
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


DECL = "LAYER W 1\nLAYER B 2\nVARIABLE DX 3\nVARIABLE DY 4\n"


class ShiftTests(unittest.TestCase):
    def read(self, s):
        tree = parse(s, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_axis_roles_values_spans_and_formatting(self):
        cases = (("2.5", "number", 2.5), ("(-2)", "number", -2), ("DX", "name", "DX"),
                 ("(-DY)", "negative", "DY"), ("(DX - 1)", "difference", ("DX", 1)))
        for x, y in itertools.product(cases, repeat=2):
            with self.subTest(x=x, y=y):
                s = DECL + "Out = SHIFT W BY " + x[0] + " " + y[0] + "\nNext { COPY W }"
                p = self.read(s)
                op = p.statements[-2].expression
                self.assertEqual((op.op, op.operands[0].name, len(op.operands)), ("SHIFT", "W", 1))
                by, = op.modifiers
                self.assertEqual((by.kind, by.source_text), ("BY", "BY "+x[0]+" "+y[0]))
                self.assertEqual(len(by.arguments), 2)
                for axis, (source, kind, value) in zip(by.arguments, (x, y)):
                    self.assertEqual((axis.source_text, s[axis.start_offset:axis.end_offset]), (source, source))
                    if kind == "number":
                        self.assertIsInstance(axis, ast.NumberLiteral)
                        self.assertEqual(axis.value, value)
                    elif kind == "name":
                        self.assertEqual(axis.name, value)
                    elif kind == "negative":
                        self.assertEqual((axis.op, axis.operand.name), ("-", value))
                    else:
                        self.assertEqual((axis.op, axis.left.name, axis.right.value), ("-", *value))
                self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_parent_owns_its_operand_or_clause(self):
        for text in ("OR SHIFT W BY 2 (-3) B", "MAGNIFY SHIFT W BY 2 (-3) BY 2",
                     "(SHIFT (W OR B) BY DX (DY)) AND W", "SHIFT\nW\nBY\n(-DX)\nDY"):
            with self.subTest(text=text):
                s = DECL + "O = " + text + "\nNext { COPY B }"
                p = self.read(s)
                n, = [n for n in p.walk() if isinstance(n, ast.DRCOp) and n.op=="SHIFT"]
                self.assertEqual(len(n.modifiers[0].arguments), 2)
                self.assertEqual(p.statements[-1].start_offset, s.index("Next"))
                self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_missing_extra_and_ungrouped_negative_offsets(self):
        for bad in ("SHIFT BY 1 2", "SHIFT W 1 2", "SHIFT W BY", "SHIFT W BY 4 -2",
                    "SHIFT W BY -4 2", "SHIFT W BY 2", 'SHIFT W BY "a" 2', 'SHIFT W BY 2 "a"',
                    "SHIFT W BY 1 2 3", "SHIFT W BY 1 2 Ghost", "SHIFT W BY 1 2 BY 3"):
            with self.subTest(bad=bad):
                s = DECL + "Check {\n" + bad + "\nCOPY B\n}\nNext { COPY W }"
                with self.assertRaises(ParseError):
                    parse(s, strict=True)
                check, following = parse(s).statements[-2:]
                error, keep = check.body
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIn("[statement_head:SHIFT -> next_statement:COPY]", error.message)
                self.assertEqual((error.source_text, keep.op, following.start_offset),
                                 (bad, "COPY", s.index("Next")))

    def test_missing_variable_refers_to_the_correct_axis(self):
        for args in ("Missing 3", "3 Missing"):
            s = DECL + "Out = SHIFT W BY " + args
            for strict in (False, True):
                d, = validate_svrf(s, strict=strict, follow_includes=False).diagnostics
                self.assertEqual((d.code, d.severity, s[d.start_offset:d.end_offset]),
                                 ("semantic.reference.scalar_undefined", "error" if strict else "warning", "Missing"))

    @unittest.skipUnless(os.environ.get("SVRF_NATIVE_EXE"), "native comparison not configured")
    def test_native_diagnostic_locations_and_recovery_context(self):
        exe = os.environ["SVRF_NATIVE_EXE"]
        for pre, post in (("", ""), ("O = ", ""), ("R {\n", "\nCOPY B\n}"), ("DMACRO M {\n", "\nCOPY B\n}")):
            s = DECL + pre + "SHIFT W BY 4 -2" + post + "\nNext { COPY W }"
            ref = parse(s).to_dict(False)
            proc = subprocess.run([exe, "--ast", "-"], input=s.encode(), capture_output=True, check=True)
            self.assertEqual(json.loads(proc.stdout), json.loads(json.dumps(ref)))
        for text, needle in (("SHIFT W BY 4 Missing", "Missing"), ("SHIFT W BY (-Missing) 4", "Missing"),
                             ("SHIFT Missing BY 4 3", "Missing")):
            s = DECL + "O = " + text
            for strict in (False, True):
                args = [exe] + (["--strict"] if strict else []) + ["--validate", "--diagnostics", "--no-includes", "-"]
                proc = subprocess.run(args, input=s.encode(), capture_output=True)
                d, = json.loads(proc.stdout)
                ref, = validate_svrf(s, strict=strict, follow_includes=False).diagnostics
                self.assertEqual((d["code"], d["severity"], d["start_offset"], d["end_offset"]),
                                 (ref.code, ref.severity, s.index(needle), s.index(needle)+len(needle)))
