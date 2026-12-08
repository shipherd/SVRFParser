import unittest
from itertools import product

from svrf_parser import ast, parse
from svrf_parser.printer import SvrfPrinter


class FillFieldTests(unittest.TestCase):
    def test_signed_coordinate_pairs_remain_separate(self):
        for signs in product((1, -1), repeat=6):
            values = [i*s for i,s in enumerate(signs,1)]
            fields = [f"({v})" if v < 0 else str(v) for v in values]
            src = "DFM SPEC FILL SHAPE P\nPOLYFILL "+" ".join(fields)+"\nTail { COPY W }"
            tree = parse(src,strict=True)
            clause = tree.statements[0].body[0]
            self.assertEqual(tree.statements[0].end_offset,clause.end_offset)
            self.assertEqual([(v.value, v.source_text) for v in clause.arguments],list(zip(values,fields)))
            fmt = SvrfPrinter().emit(tree)
            self.assertIn("POLYFILL "+" ".join(fields),fmt)
            self.assertTrue(tree.structurally_equal(parse(fmt,strict=True)))

    def test_subtraction_and_signed_scalar_are_distinct(self):
        for head in ("POLYFILL", "RECTFILL", "STRETCHFILL", "ARRAYFILL", "OUTPUT"):
            src = "DFM SPEC FILL SHAPE P\n"+head+" (13 - 5) (-2) 4 3 (-V) 1"
            tree = parse(src,strict=True)
            args = tree.statements[0].body[0].arguments
            self.assertEqual([type(v) for v in args], [ast.BinaryOp, ast.NumberLiteral, ast.NumberLiteral,
                                                      ast.NumberLiteral, ast.UnaryOp, ast.NumberLiteral])
            self.assertEqual((args[0].op,args[1].value,args[-2].op),("-",-2,"-"))
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))

    def test_repeated_vertex_and_separate_outputs_survive(self):
        src = ('DFM SPEC FILL Cell\nPOLYFILL\nOUTPUT "a" 0 2 (-6) 3 2 4 2 4 9 2 3 (-5) 1 4\n'
               'OUTPUT "b" 1 2 9 (-4) 0 7\nSTEP 1')
        tree = parse(src,strict=True)
        p, a, b, step = tree.statements[0].body
        self.assertEqual((p.keywords,a.keywords,b.keywords,step.keywords),(["POLYFILL"],["OUTPUT"],["OUTPUT"],["STEP"]))
        self.assertEqual([v.value for v in a.arguments],["a",0,2,-6,3,2,4,2,4,9,2,3,-5,1,4])
        self.assertEqual([v.value for v in b.arguments],["b",1,2,9,-4,0,7])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
