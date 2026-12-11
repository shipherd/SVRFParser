"""Value, grammar and scope oracles for ordinary numeric expressions."""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from svrf_parser import parse, parse_with_diagnostics, validate_svrf
from svrf_parser.numeric_expression import constant_number
from svrf_parser.printer import SvrfPrinter
from tests.measurement_cases import cases as measurement_cases


VALUES = {
    "CEIL(-1.75)": -1, "FLOOR(-1.25)": -2, "TRUNC(-1.75)": -1, "sqrt(2.25)": 1.5,
    "ABS(-33)": 33, "EXP(1)": 2.718281828459045, "LOG(2)": 0.6931471805599453,
    "SIN(.5)": .479425538604203, "COS(.5)": .8775825618903728, "TAN(.5)": .5463024898437905,
    "MIN(1, -2)": -2, "MAX(-4, -1)": -1, "min (6, MAX(4, 9))": 6,
    "2 ^ 3 ^ 2": 64, "2 * 3 ^ 2": 36, "(-2 ^ 2)": 4, "7.5 % 2": 1.5, "-6 % 2": 0,
    "!-2": 0, "!0": 1, "!2": 0, "~-2": 1, "~0": 1, "~2": 0, "!~2": 1,
}
ANGLE = "DRC TOLERANCE LENGTH "
DISTANCE = "DRC TOLERANCE WITH EDGE "
ANGLE_ERR = "semantic.drc_tolerance.angle"
DIST_ERR = "semantic.drc_tolerance.distance"
BASE = "LAYER W 1\nE=ANGLE W == 0\n"


def errors(src):
    return [(d.code, src[d.start_offset:d.end_offset]) for d in
            validate_svrf(src, strict=True, follow_includes=False).diagnostics]


def cases():
    yield from measurement_cases()
    for expr, result in VALUES.items():
        # Independent upper and lower oracles, away from libm rounding noise.
        for delta, code in ((.00001, None), (-.00001, DIST_ERR)):
            for term in (f"({expr}) - ({result})", f"({result}) - ({expr})"):
                arg = f"(({term}) + ({delta}))"
                yield DISTANCE+arg, [(code, arg)] if code else []
    for head, code, bad in ((ANGLE, ANGLE_ERR, 181), (DISTANCE, DIST_ERR, -1),
                            ("Out=LENGTH W >= ", "semantic.edge_length.length", -1),
                            ("Out=PATH LENGTH E >= ", "semantic.path_length.length", -1),
                            ("Out=PATH LENGTH E < 4 ANGULAR TOLERANCE >= ", "semantic.path_length.angle", -1)):
        for expr in list(VALUES)[:12]:
            for value in (bad, 0):
                arg = f"({value} + 0 * {expr})"
                site = (">= " if head.endswith(">= ") else "")+arg
                yield BASE+head+arg, [(code, site)] if value else []
    for expr, code, site in (("ABS(2, 3)", "arity", "ABS(2, 3)"), ("MAX(2)", "arity", "MAX(2)"),
                             ("MIN()", "arity", "MIN()"), ("SIN(ABS(1, 2))", "arity", "ABS(1, 2)"),
                             ("(1 + NoSuch(9))", "function", "NoSuch(9)"),
                             ("(2 < 3)", "expression", "(2 < 3)"), ("COPY W", "expression", "COPY W")):
        yield BASE+ANGLE+expr, [("semantic.numeric."+code, site)]
    yield "VARIABLE Unused MIN(7)", [("semantic.numeric.arity", "MIN(7)")]
    yield BASE+"Out=PATH LENGTH (ABS(2)) < 3", [("semantic.path_length.layer_kind", "(ABS(2))")]
    yield BASE+"Out=LENGTH (ABS(-2)) < !0", []
    for expr in ("SQRT(-1)", "1 / 0", "2 % 0", "LOG(0)", "0 ^ -1", "(-2) ^ .5"):
        yield ANGLE+f"(181 + 0 * ({expr}))", [("semantic.numeric.domain", f"({expr})")]
    for expr in ("EXP(10000)", "10 ^ 9999", "-5 % 2", "5 % -2"):
        yield ANGLE+f"(181 + 0 * ({expr}))", []
    for pre, expected in (
        ("VARIABLE A 180\nVARIABLE B (A + !0)", True),
        ("VARIABLE A -181\nVARIABLE B ABS(A)", True),
        ('VARIABLE A 181\nVARIABLE B "A"', False),
        ("VARIABLE A ENVIRONMENT\nVARIABLE B A * 2", False),
        ('VARIABLE A "181" "2"\nVARIABLE B A', False),
        ("#IFDEF Mode\nVARIABLE A 179\n#ELSE\nVARIABLE A 179\n#ENDIF\nVARIABLE B (A+2)", True),
        ("#IFDEF Mode\nVARIABLE A 181\n#ELSE\nVARIABLE A 2\n#ENDIF\nVARIABLE B A", False)):
        yield pre+"\n"+ANGLE+"B", [(ANGLE_ERR, "B")] if expected else []
    yield "#IFDEF Mode\nVARIABLE A 181\n#ENDIF\nVARIABLE B A\n"+ANGLE+"B", [("semantic.reference.conditional", "A")]
    yield "#ENCRYPT\r\nVARIABLE Cap 179\r\nVARIABLE Limit MAX(Cap, 181)\r\n"+ANGLE+"Limit\r\n#ENDCRYPT", [(ANGLE_ERR, "Limit")]
    yield "VARIABLE A 181\nDMACRO Mac A {\n VARIABLE B A\n "+ANGLE+"B\n}", []
    yield ("VARIABLE Local 2\nDMACRO One {\n VARIABLE Local 181\n "+ANGLE+"Local\n}\n"
           "DMACRO Two {\n VARIABLE Local 3\n "+ANGLE+"Local\n}\n"+ANGLE+"Local"), [(ANGLE_ERR, "Local")]
    yield DISTANCE+"(1"+" - 1"*130+")", [(DIST_ERR, "(1"+" - 1"*130+")")]
    chain = ["VARIABLE V0 181"]+[f"VARIABLE V{i} MAX(V{i-1}, V{i-1})" for i in range(1, 151)]
    yield "\n".join(chain+[ANGLE+"V150"]), [(ANGLE_ERR, "V150")]


class NumericExpressions(unittest.TestCase):
    def test_evaluated_values_and_format(self):
        for expr, result in VALUES.items():
            with self.subTest(expr=expr):
                tree = parse("VARIABLE V "+expr, strict=True)
                node, = tree.statements[0].values
                self.assertAlmostEqual(constant_number(node), result, places=12)
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_diagnostics(self):
        for src, expected in cases():
            with self.subTest(src=src[-100:]):
                self.assertEqual(errors(src), expected)

    def test_separators_and_recovery(self):
        for call, bad in (("MIN(1 2)", "2"), ("MIN(,1)", ","), ("MAX(1,,2)", ","), ("ABS(1,)", ")")):
            src = ANGLE+call+"\nKeep { COPY W }"
            tree, ds = parse_with_diagnostics(src)
            self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], [("parser.parse_error", bad)])
            self.assertEqual(tree.statements[-1].name, "KEEP")
        self.assertEqual(errors(ANGLE+"MIN(\r\n 1\r\n ,\r\n 2\r\n)"), [])

    def test_extreme_literals_do_not_become_zero_or_identifiers(self):
        for spelling in ("1E+999", "-1e999", "1e-999", "-1e-999", "."+"0"*330+"1"):
            src = "VARIABLE Cap (("+spelling+"))"
            tree = parse(src, strict=True)
            value, = tree.statements[0].values
            self.assertIsNone(constant_number(value))
            formatted = SvrfPrinter().emit(tree)
            self.assertIn(spelling, formatted)
            self.assertEqual(SvrfPrinter().emit(parse(formatted, strict=True)), formatted)
        for expr in ("1e-999", "1e-300 * 1e-300", "1e-300 / 1e300", "1e-100 ^ 10", "EXP(-10000)"):
            self.assertEqual(errors(BASE+f"Out=LENGTH W < ({expr})"), [])
        for expr in ("0e-999", "0 * 1e-300", "0 / 1e300", "0 ^ 5"):
            self.assertEqual(errors(BASE+f"Out=LENGTH W < ({expr})"), [("semantic.edge_length.length", f"< ({expr})")])

    @unittest.skipUnless(os.environ.get("SVRF_NATIVE_EXE"), "native parser not configured")
    def test_native_strict_diagnostics(self):
        rows = list(cases())
        with TemporaryDirectory() as tmp:
            paths = []
            for i, (src, _) in enumerate(rows):
                p = Path(tmp)/str(i)
                p.write_bytes(src.encode())
                paths.append(str(p))
            r = subprocess.run([os.environ["SVRF_NATIVE_EXE"], "--strict", "--validate", "--no-includes",
                                "--no-classify-external", "--diagnostics", "--files-from", "-"],
                               input=("\n".join(paths)+"\n").encode(), capture_output=True, timeout=90)
            self.assertEqual(r.returncode, 1)
            for (src, expected), line in zip(rows, r.stdout.splitlines(), strict=True):
                with self.subTest(src=src[-100:]):
                    self.assertEqual([(d["code"], src[d["start_offset"]:d["end_offset"]])
                                      for d in json.loads(line)], expected)
