"""Structural oracles for layer Boolean primaries and geometric AND options."""

import itertools
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


class BooleanGeometryTests(unittest.TestCase):
    def test_boolean_list_spans_include_every_reduced_operand(self):
        for op in ("OR", "XOR"):
            expr = f"(A AND B) {op} C D E"
            value = parse("Result = " + expr, strict=True).statements[0].expression
            self.assertEqual(value.source_text, expr)
            self.assertEqual(value.left.source_text, f"(A AND B) {op} C D")
            self.assertEqual(value.left.left.source_text, f"(A AND B) {op} C")

    def test_mode_position_never_changes_layer_order(self):
        rows, expected = [], []
        for mode in ("CONNECTED", "NOT CONNECTED", "LVSCAREFUL"):
            for parts in itertools.permutations(("First", "Second", "AND", mode)):
                rows.append(f"V{len(rows)} = " + " ".join(parts))
                expected.append((mode, [x for x in parts if x in {"First", "Second"}]))
        text = "\n".join(rows)
        tree = parse(text, strict=True)
        self.assertEqual(len(tree.statements), len(expected))
        for n, (mode, names) in zip(tree.statements, expected):
            op = n.expression
            self.assertIsInstance(op, ast.DRCOp)
            self.assertEqual((op.op, op.modifiers, op.constraints), ("AND", [mode], []))
            self.assertEqual([v.source_text for v in op.operands], names)
            self.assertEqual([v.name for v in op.operands], [s.upper() for s in names])
            site = op.modifier_site(0)
            self.assertEqual(text[site.start_offset:site.end_offset], mode)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_count_and_interval_positions_in_rule_bodies(self):
        rows = [parts for bounds in ((">= 2",), (">= 2", "< 4"))
                for parts in itertools.permutations(("Base", "AND", *bounds))]
        text = "\n".join(f"Check{i} {{ " + " ".join(parts) + " }" for i, parts in enumerate(rows))
        tree = parse(text, strict=True)
        for rule, parts in zip(tree.statements, rows):
            op, = rule.body
            self.assertEqual(op.op, "AND")
            self.assertEqual([v.source_text for v in op.operands], ["Base"])
            self.assertEqual([c.source_text for c in op.constraints], [w for w in parts if w[0] in "<>"])
            self.assertEqual(op.modifiers, [])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_pratt_precedence_and_explicit_layer_difference(self):
        def shape(n):
            if isinstance(n, ast.LayerRef):
                return n.name
            if isinstance(n, ast.BinaryOp):
                return (n.op, shape(n.left), shape(n.right))
            return (n.op, *n.modifiers, *(shape(v) for v in n.operands))
        for text, expected in (
                ("A AND B OR C", ("OR", ("AND", "A", "B"), "C")),
                ("A OR B AND C", ("OR", "A", ("AND", "B", "C"))),
                ("A AND B AND C", ("AND", ("AND", "A", "B"), "C")),
                ("A AND B NOT C", ("NOT", ("AND", "A", "B"), "C")),
                ("A AND B NOT CONNECTED::Key", ("NOT", ("AND", "A", "B"), "CONNECTED::KEY")),
                ("A AND (B OR C) NOT CONNECTED OR D", ("OR", ("AND", "NOT CONNECTED", "A", ("OR", "B", "C")), "D")),
                ("Flag ? A AND B CONNECTED : C", ("?:", "FLAG", (":", ("AND", "CONNECTED", "A", "B"), "C"))),
                ("NOT A B", ("NOT", "A", "B")), ("A NOT B", ("NOT", "A", "B")), ("A B NOT", ("NOT", "A", "B"))):
            with self.subTest(text=text):
                tree = parse("X = " + text, strict=True)
                stmt, = tree.statements
                self.assertEqual(shape(stmt.expression), expected)
                self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_continuations_do_not_steal_statements_or_quoted_names(self):
        src = ('X = AND\n  (COPY A)\n  (COPY B)\nNOT CONNECTED\n'
               'Y = M AND "CONNECTED"\nM OR N\nCONNECTED = COPY M\n')
        x, y, independent, definition = parse(src, strict=True).statements
        self.assertEqual(x.expression.modifiers, ["NOT CONNECTED"])
        self.assertEqual([v.op for v in x.expression.operands], ["COPY", "COPY"])
        self.assertIsInstance(y.expression.right, ast.StringLiteral)
        self.assertEqual((independent.op, definition.name), ("OR", "CONNECTED"))
        recovered, ds = parse_with_diagnostics("Bad = AND M >=\nGood = COPY M")
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        self.assertEqual(recovered.statements[-1].name, "GOOD")

    def test_validation_reports_the_offending_option_or_bound(self):
        before = "LAYER M 1\nLAYER N 2\nVARIABLE Bound 3\nX = "
        for text, code, where in (
                ("AND M CONNECTED", "arity", "CONNECTED"), ("M AND N > 2", "arity", "> 2"),
                ("AND M N CONNECTED LVSCAREFUL", "mode_conflict", "LVSCAREFUL"),
                ("AND M N LVSCAREFUL NOT CONNECTED", "mode_conflict", "NOT CONNECTED"),
                ("M AND == -1", "count", "-1"), ("M AND < 0", "count", "0"),
                ("M AND >= 2.5", "count", "2.5"), ("M AND > 2 >= 3", "interval", ">= 3"),
                ("M AND < 6 >= 2 > 3", "interval", "> 3")):
            with self.subTest(text=text):
                src = before + text
                ds = validate_svrf(src, strict=True).diagnostics
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], [("semantic.boolean."+code, where)])
        for expr in ("AND M <= 0", "AND M != 0", "AND M < 7 >= Bound", "AND M == 2.0"):
            self.assertEqual(validate_svrf(before+expr, strict=True).diagnostics, [])

    def test_only_nodal_modes_make_an_extraction_input_dependent(self):
        base = "LAYER A 1\nLAYER B 2\nLAYOUT SYSTEM GDSII\n"
        for option in ("CONNECTED", "NOT CONNECTED", "LVSCAREFUL", ""):
            for enabled in (False, True):
                src = base + ("DRC INCREMENTAL CONNECT YES\n" if enabled else "")
                src += "X = A AND B " + option + "\nY = COPY X\nCONNECT Y"
                ds = validate_svrf(src, follow_includes=False).diagnostics
                want = [] if enabled or option in {"", "LVSCAREFUL"} else [("semantic.connect.dependent_layer", "Y")]
                self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], want)

    def test_qualified_and_has_layer_inputs_even_in_a_ternary(self):
        src = "VARIABLE Flag 1\nLAYER C 3\nX = Flag ? A AND B CONNECTED : C"
        ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                         [("semantic.reference.undefined", "A"), ("semantic.reference.undefined", "B")])
