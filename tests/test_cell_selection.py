"""Cell-filter boundaries, literal spelling and static contracts."""

import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


class CellSelectionTests(unittest.TestCase):
    def test_names_stay_in_their_own_clauses(self):
        tail = ('WITH PROPERTY Tag tag WITH PROPERTY "Run Mode" prop NOT WITH PROPERTY 007 '
                'INSIDE PLACEMENT Child "Unit*" WITH PLACEMENT PROPERTY P::Key '
                'NOT INSIDE PLACEMENT Spare NOT WITH PLACEMENT PROPERTY p::Key')
        expected = [
            ("WITH PROPERTY", ["Tag", "tag"]), ("WITH PROPERTY", ['"Run Mode"', "prop"]),
            ("NOT WITH PROPERTY", ["007"]), ("INSIDE PLACEMENT", ["Child", '"Unit*"']),
            ("WITH PLACEMENT PROPERTY", ["P::Key"]), ("NOT INSIDE PLACEMENT", ["Spare"]),
            ("NOT WITH PLACEMENT PROPERTY", ["p::Key"]),
        ]
        for op in ("INSIDE CELL", "NOT INSIDE CELL"):
            for body in (f'{op} M "Top*"', f'M {op} "Top*"'):
                with self.subTest(body=body):
                    src = f'LAYER M 1\nA = {body} {tail}'
                    result = validate_svrf(src, strict=True)
                    self.assertEqual(result.diagnostics, [])
                    tree = result.program
                    expr = tree.statements[1].expression
                    self.assertEqual([v.source_text for v in expr.operands], ["M", '"Top*"'])
                    self.assertEqual([(m.kind, [src[v.start_offset:v.end_offset] for v in m.arguments])
                                      for m in expr.modifiers], expected)
                    for m in expr.modifiers:
                        self.assertEqual(m.source_text, m.kind + " " + " ".join(v.source_text for v in m.arguments))
                        for v in m.arguments:
                            if isinstance(v, ast.LayerRef):
                                self.assertEqual(v.name, v.source_text)
                    self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_outer_operators_and_next_statements_are_not_filters(self):
        prefix = 'A = M NOT INSIDE CELL "*" WITH PROPERTY Tag '
        for suffix, op in (("AND N", "AND"), ("NOT INSIDE N", "NOT INSIDE"),
                           ('NOT WITH TEXT "T"', "NOT WITH TEXT")):
            with self.subTest(op=op):
                x = parse(prefix + suffix, strict=True).statements[0].expression
                self.assertEqual(x.op, op)
                cell = x.left if isinstance(x, ast.BinaryOp) else x.operands[0]
                self.assertEqual(cell.modifiers[0].arguments[0].name, "Tag")
        src = 'A = M INSIDE CELL\n CellX\n NOT\n WITH\n PROPERTY\n Tag\nM AND N\nCIRCLE = COPY N'
        a, b, c = parse(src, strict=True).statements
        self.assertEqual((a.expression.operands[1].name, a.expression.modifiers[0].kind,
                          a.expression.modifiers[0].arguments[0].name, b.op, c.name),
                         ("CellX", "NOT WITH PROPERTY", "Tag", "AND", "CIRCLE"))

    def test_list_text_and_layer_names_have_different_roles(self):
        src = ('LAYER M 1\nA = INSIDE CELL M LIST MyList WITH LAYER HIER Aux 7 '
               'WITH_TEXT MARKER TEXT_LAYER Labels ?Pin??0 NOT CIRCLE TOLERANCE_E 0.5')
        check = validate_svrf(src, strict=True)
        self.assertEqual(sorted(src[d.start_offset:d.end_offset] for d in check.diagnostics), ["Aux", "Labels"])
        x = check.program.statements[1].expression
        self.assertEqual(x.modifiers[0].arguments[0].name, "MyList")
        self.assertEqual(x.modifiers[2].arguments[1].value, "?Pin??0")
        self.assertEqual(x.modifiers[-2], "NOT CIRCLE")
        self.assertTrue(check.program.structurally_equal(parse(SvrfPrinter().emit(check.program), strict=True)))

    def test_required_continuations_before_boolean_or_placement_property(self):
        for tail in ("WITH PROPERTY\n prop AND M", "WITH LAYER HIER\n Aux AND M",
                     "INSIDE PLACEMENT\n Unit WITH PLACEMENT PROPERTY\n Tag AND M",
                     "NOT STADIUM TOLERANCE_R\n 0.5 AND M"):
            with self.subTest(tail=tail):
                src = 'A = M INSIDE CELL "Top" ' + tail
                tree = parse(src, strict=True)
                expr = tree.statements[0].expression
                self.assertEqual(expr.op, "AND")
                self.assertTrue(tree.structurally_equal(parse(src.replace("\n", ""), strict=True)))

    def test_diagnostics_point_to_the_conflicting_clause_or_layer(self):
        for op, tail, code, site in (
                ("INSIDE CELL", "MyCell LIST Names", "filter_conflict", "LIST Names"),
                ("INSIDE CELL", "LIST A LIST B", "filter_conflict", "LIST B"),
                ("INSIDE CELL", "Cell WITH PLACEMENT PROPERTY T", "filter_conflict", "WITH PLACEMENT PROPERTY T"),
                ("NOT INSIDE CELL", "Cell NOT WITH PROPERTY X NOT WITH PROPERTY Y", "filter_conflict", "NOT WITH PROPERTY Y"),
                ("INSIDE CELL", "Cell WITH PROPERTY X WITH MATCH GOLDEN", "filter_conflict", "WITH PROPERTY X"),
                ("INSIDE CELL", "Cell OVER 1 WITH PROPERTY X", "filter_conflict", "WITH PROPERTY X"),
                ("NOT INSIDE CELL", "Cell WITH LAYER M N INSIDE PLACEMENT C", "filter_conflict", "INSIDE PLACEMENT C"),
                ("INSIDE CELL", "Cell PRIMARY ONLY NOT INSIDE PLACEMENT C", "filter_conflict", "NOT INSIDE PLACEMENT C"),
                ("NOT INSIDE CELL", "Cell WITH LAYER HIER M N", "filter_layer_count", "N"),
                ("INSIDE CELL", "", "selector", "INSIDE CELL M")):
            with self.subTest(tail=tail):
                src = f'LAYER M 1\nLAYER N 2\nA = {op} M {tail}'
                ds = validate_svrf(src, strict=True).diagnostics
                self.assertIn(("semantic.cell." + code, site), [(d.code, src[d.start_offset:d.end_offset]) for d in ds])

    def test_missing_argument_does_not_consume_next_assignment(self):
        for tail in ("WITH PROPERTY", "NOT WITH PLACEMENT PROPERTY", "WITH_TEXT TEXT_LAYER M", "LIST"):
            src = f'A = M INSIDE CELL "Top" {tail}\nGood = COPY M'
            with self.subTest(tail=tail):
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.assertEqual(tree.statements[-1].name, "GOOD")
