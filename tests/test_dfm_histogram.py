import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import LAYER_EXPRESSION, LITERAL_STRING, SCALAR_EXPRESSION, annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter


BASE = "DFM HISTOGRAM dist.txt A PROPERTY amount"
DECL = "LAYER W 1\nA = DFM PROPERTY W [score = AREA(W)]\nVARIABLE V 8\n"


class HistogramTests(unittest.TestCase):
    def read(self, source):
        tree = parse(source, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def test_complete_operation_and_token_ownership(self):
        for sep in (" ", "\n"):
            src = sep.join(("DFM", "HISTOGRAM", '"Mixed Report.dat"', "A", "Scope::Other", "PROPERTY",
                            '"WidthScore"', "BY", "CELL", "NOEMPTY", "ACCUMULATE", "NOPSEUDO",
                            "BINS", "(V + 1)", "MIN", "AUTO", "MAX", "20.5", "COMMENT", '"note one"',
                            "COMMENT", "MixedCase"))
            tree = self.read(src + "\nNext { COPY W }")
            op, after = tree.statements
            self.assertEqual((op.op, op.source_text, after.name), ("DFM HISTOGRAM", src, "NEXT"))
            dest, a, b = op.operands
            self.assertEqual([dest.value, a.name, b.name], ["Mixed Report.dat", "A", "SCOPE::OTHER"])
            prop, cell, bins, mini, maxi, first, second = op.modifiers
            self.assertEqual([v.kind for v in op.modifiers],
                             ["PROPERTY", "BY CELL", "BINS", "MIN AUTO", "MAX", "COMMENT", "COMMENT"])
            self.assertEqual((prop.arguments[0].value, prop.arguments[0].source_text), ("WidthScore", '"WidthScore"'))
            self.assertEqual(cell.source_text, sep.join(("BY", "CELL", "NOEMPTY", "ACCUMULATE", "NOPSEUDO")))
            self.assertEqual([(v.kind, v.source_text) for v in cell.arguments],
                             [(k, k) for k in ("NOEMPTY", "ACCUMULATE", "NOPSEUDO")])
            self.assertEqual((bins.arguments[0].source_text, mini.arguments, maxi.arguments[0].value),
                             ("(V + 1)", [], 20.5))
            self.assertEqual([v.arguments[0].value for v in (first, second)], ["note one", "MixedCase"])
            roles = annotate_expression_contexts(tree)
            for value, role in ((dest, LITERAL_STRING), (a, LAYER_EXPRESSION), (b, LAYER_EXPRESSION),
                                (prop.arguments[0], LITERAL_STRING), (first.arguments[0], LITERAL_STRING),
                                (bins.arguments[0].left, SCALAR_EXPRESSION)):
                self.assertIn(role, roles.get(value))

    def test_binning_alternatives_and_independent_statements(self):
        for tail, kind in (("", None), ("BIN 4", "BINS"), ("BINS V", "BINS"), ("AVERAGE 3", "AVERAGE"),
                           ("STEP 0.125", "STEP"), ("MIN (-2)", "MIN"), ("MAX AUTO", "MAX AUTO")):
            src = DECL + "R {\n" + BASE + " " + tail + "\nCOPY W\n}"
            op, copy = self.read(src).statements[-1].body
            self.assertEqual(([v.kind for v in op.modifiers], copy.op), (["PROPERTY"] + ([kind] if kind else []), "COPY"))
            self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)
        for line in ("BINS = COPY W", "COMMENT::Next { COPY W }", "PROPERTY { COPY W }"):
            op, other = self.read(BASE + "\n" + line).statements
            self.assertEqual(op.source_text, BASE)
            self.assertNotIsInstance(other, ast.ErrorNode)

    def test_invalid_syntax_preserves_next_definition(self):
        forms = ["DFM HISTOGRAM", "DFM HISTOGRAM PROPERTY x", "DFM HISTOGRAM f PROPERTY x",
                 "DFM HISTOGRAM f A", "DFM HISTOGRAM f A PROPERTY", "DFM HISTOGRAM f A BINS 1",
                 "DFM HISTOGRAM f (COPY A) PROPERTY n"]
        forms += [BASE + " " + tail for tail in ("BINS", "MIN MAX AUTO", "MAX AUTO MAX 5", "STEP 1 BINS 3",
                  "BINS 1 AVERAGE 2", "BY", "BY NOEMPTY", "BY CELL NOPSEUDO NOPSEUDO", "ACCUMULATE",
                  "BY CELL BINS 4 NOEMPTY", "PROPERTY other", "COMMENT", 'BINS "not numeric"')]
        for bad in forms:
            with self.subTest(bad=bad):
                src = bad + "\nNext { COPY W }"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name, "NEXT")

    def test_static_diagnostics_target_values_not_literal_names(self):
        for strict in (False, True):
            src = DECL + BASE + ' BINS (3 / 2) COMMENT "Unresolved Name"'
            d, = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual((d.code, d.severity, src[d.start_offset:d.end_offset]),
                             ("semantic.histogram.bin_count", "error", "(3 / 2)"))
            src = DECL + 'DFM HISTOGRAM MissingFile "Missing Layer" PROPERTY MissingProp STEP MissingStep COMMENT MissingText'
            ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual({(d.code, src[d.start_offset:d.end_offset]) for d in ds},
                             {("semantic.reference.undefined", '"Missing Layer"'),
                              ("semantic.reference.scalar_undefined", "MissingStep")})
