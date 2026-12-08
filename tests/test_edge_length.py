"""Edge, path and scalar lengths must remain distinct in the same deck."""
from itertools import permutations, product
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


OPS = ("LENGTH", "NOT LENGTH")
TOLERANCES = ("DRC TOLERANCE LENGTH", "DRC TOLERANCE COINCIDENT EDGE", "DRC TOLERANCE WITH EDGE")
BASE = "LAYER Wire 1\nLAYER Other 2\nLAYER SetA Wire Other\nEd = ANGLE Wire == 0\nPoly = COPY Wire\n"


def diagnostics(src):
    return [(d.code, src[d.start_offset:d.end_offset]) for d in validate_svrf(src, strict=True, follow_includes=False).diagnostics]


class EdgeLengthTests(unittest.TestCase):
    def test_field_orders_and_full_original_spans(self):
        for op, sep, fields in product(OPS, (" ", "\r\n"), permutations(("head", "layer", "bounds"))):
            parts = {"head": op.lower(), "layer": "Ns::Wire", "bounds": ">= .5 < Lim"}
            rhs = sep.join(parts[k] for k in fields)
            src = "Out = "+rhs
            with self.subTest(rhs=rhs):
                tree = parse(src, strict=True)
                n = tree.statements[0].expression
                self.assertEqual((type(n), n.op, n.source_text, n.modifiers), (ast.DRCOp, op, rhs, []))
                x, = n.operands
                self.assertEqual((type(x), x.name, x.start_offset, x.end_offset),
                                 (ast.LayerRef, "NS::WIRE", src.index("Ns::Wire"), src.index("Ns::Wire")+8))
                for c, (symbol, value) in zip(n.constraints, ((">=", ".5"), ("<", "Lim")), strict=True):
                    text = symbol+" "+value
                    start = src.index(text)
                    self.assertEqual((c.op, c.start_offset, c.end_offset, c.value.start_offset, c.value.source_text),
                                     (symbol, start, start+len(text), start+len(symbol)+1, value))
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_bounds_layer_kinds_and_derived_edge_output(self):
        base = BASE+"Bad = OFFGRID Wire 1\nAlias = Bad\nVARIABLE Lim -2\n"
        for op in OPS:
            for layer in ("0", "1048575", "Wire", '"Wire"', "SetA", "Poly", "Ed", "(COPY 2)", "(LENGTH Wire < 2)"):
                self.assertEqual(diagnostics(base+"Out = "+op+" "+layer+" >= 0"), [], layer)
            for layer in ("Bad", "Alias", "(-1)", "1048576", ".5"):
                self.assertEqual(diagnostics(base+"Out = "+op+" "+layer+" >= 0"),
                                 [("semantic.edge_length.layer_kind", layer)])
            self.assertEqual(diagnostics(base+"Out = "+op+" (COPY .5) >= 0"),
                             [("semantic.copy.layer_kind", ".5")])
            for bound, code, site in (("< -1", "length", "< -1"), ("< 0", "length", "< 0"),
                                      ("> Lim", "length", "> Lim"), ("> 2 <= 2", "length_interval", "<= 2"),
                                      ("<= 1 <= 2", "length_interval", "<= 2"), ("> 1 < 3 != 2", "length_interval", "!= 2")):
                self.assertEqual(diagnostics(base+"Out = "+op+" Wire "+bound), [("semantic.edge_length."+code, site)])
            for bound in ("== 0", "!= 0", "<= 0", ">= 1.5 <= 2", "< 4 > 1", "<= 0 >= 0"):
                self.assertFalse(diagnostics(base+"Out = "+op+" Wire "+bound))
            self.assertEqual(diagnostics(base+"Measured = "+op+" Wire < 3\nY = VERTEX Measured > 3"),
                             [("semantic.polygon_selection.layer_kind", "Measured")])
            self.assertFalse(diagnostics(base+"Measured = "+op+" Wire < 3\nY = PATH LENGTH Measured > 2"))

    def test_rule_boundaries_errors_and_scalar_calls(self):
        for op in OPS:
            for rhs in (op, op+" Wire", op+" < 2", op+" Wire < 2 Extra", op+" Wire < 2 ANGULAR TOLERANCE < 3"):
                src = "Broken = "+rhs+"\nKeep { COPY Wire }"
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds, rhs)
                self.assertEqual(tree.statements[-1].name, "KEEP")
        src = (BASE+"R {\nWire LENGTH < 2\nNOT LENGTH Wire <= 3\nEd PATH LENGTH < 5\n"
               "NOT PATH LENGTH Poly > 6\n}\nX = LENGTH(Wire)\nY = NOT LENGTH(Wire)\n"
               "F = DFM PROPERTY Wire [q = LENGTH(Wire) < 2]\n")
        tree = parse(src, strict=True)
        r, x, y, f = tree.statements[-4:]
        self.assertEqual([n.op for n in r.body], ["LENGTH", "NOT LENGTH", "PATH LENGTH", "NOT PATH LENGTH"])
        self.assertEqual((type(x.expression), type(y.expression.operand)), (ast.UnaryOp, ast.UnaryOp))
        expr = f.expression.modifiers[0].expression
        self.assertEqual((type(expr.left), expr.left.name), (ast.FuncCall, "LENGTH"))
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_qualified_names_are_not_multiword_primaries(self):
        for name in ("Ns::Path", "Ns::Length", "Ns:Other"):
            for op in OPS:
                n = parse("X="+name+" "+op+" < 4", strict=True).statements[0].expression
                self.assertEqual((n.op, n.operands[0].source_text), (op, name))

    def test_tolerance_domains_expressions_and_recovery(self):
        for head in TOLERANCES:
            angle = head == TOLERANCES[0]
            for text, invalid in (("0", False), ("180", False), ("180.01", angle), ("(90 * 2)", False),
                                  ("Cap + 1", angle), ("-0.5", True), ("1800 / 2", angle)):
                src = "VARIABLE Cap 180\r\n"+head+" "+text
                n = parse(src, strict=True).statements[-1]
                self.assertEqual((n.keywords, len(n.arguments), n.arguments[0].source_text), (head.split(), 1, text))
                expected = [("semantic.drc_tolerance."+("angle" if angle else "distance"), text)] if invalid else []
                self.assertEqual(diagnostics(src), expected, src)
            self.assertEqual(diagnostics(head+" Unset"), [("semantic.reference.scalar_undefined", "Unset")])
            for tail in ("", ' "4"', " 1 2", " 1 word"):
                tree, ds = parse_with_diagnostics(head+tail+"\nKeep { COPY Wire }")
                self.assertTrue(ds, head+tail)
                self.assertEqual(tree.statements[-1].name, "KEEP")
            tree = parse(head.lower()+"\r\n 7.5\r\nLAYER Wire 1", strict=True)
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_branch_and_protected_numeric_values(self):
        for prefix, suffix in (("", ""), ("#ENCRYPT\n", "#ENDCRYPT\n"),
                               ("#!tvf\ntvf::VERBATIM {\n", "}\n")):
            src = prefix+BASE+("#IFDEF Branch\nVARIABLE Cap 181\nDRC TOLERANCE LENGTH Cap\n"
                              "#ELSE\nVARIABLE Cap 3\nDRC TOLERANCE LENGTH Cap\n#ENDIF\n"
                              "DRC TOLERANCE LENGTH Cap\n")+suffix
            self.assertEqual(diagnostics(src), [("semantic.drc_tolerance.angle", "Cap")])
