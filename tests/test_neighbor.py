"""Count, distance, ordered inputs and rectangular-neighbor options are distinct fields."""
from itertools import permutations
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


class NeighborTests(unittest.TestCase):
    def test_field_order_and_layout(self):
        for op in ("WITH NEIGHBOR", "NOT WITH NEIGHBOR"):
            forms = []
            for order in permutations((op, "Wire Gate", "== 2", "SPACE <= Gap")):
                for join in (" ", "\n"):
                    forms.append(join.join(order))
            src = "\n".join("R"+str(i)+" {\nOut = "+rhs+"\n}" for i,rhs in enumerate(forms))
            tree = parse(src, strict=True)
            for block, rhs in zip(tree.statements,forms,strict=True):
                stmt, = block.body
                n = stmt.expression
                self.assertEqual((n.op,n.source_text,[a.name for a in n.operands]), (op,rhs,["WIRE","GATE"]))
                c, = n.constraints
                f, = n.modifiers
                distance, = f.arguments
                self.assertEqual((c.op,c.value.value,c.source_text), ("==",2,"== 2"))
                self.assertEqual((f.kind,f.source_text,distance.op,distance.value.name), ("SPACE","SPACE <= Gap","<=","GAP"))
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
            for wrapper in ("{}","R {{\n{}\n}}","DMACRO F {{\n{}\n}}"):
                src = "\n".join(wrapper.format(rhs)+"\nKeep"+str(i)+" = COPY Wire" for i,rhs in enumerate(forms))
                rows = parse(src,strict=True).statements
                self.assertEqual(len(rows),2*len(forms))
                for entry,rhs in zip(rows[::2],forms,strict=True):
                    node = entry if wrapper == "{}" else entry.body[0]
                    self.assertEqual((node.op,node.source_text,[a.name for a in node.operands]), (op,rhs,["WIRE","GATE"]))

    def test_nested_and_reordered_fields(self):
        src = ("R {\nOut=CENTERS TIE OCTAGONAL ONLY (A OR B) SQUARE WITH\nNEIGHBOR "
               "(OR C D) >= 1 < 5 INSIDE OF LAYER\nMask SPACE > Min <= (Max+1)\n"
               "Sel=Wire NOT\nWITH NEIGHBOR == 0 SPACE <= Dim\nNOT\nCONNECTED\n}")
        first, second = (x.expression for x in parse(src, strict=True).statements[0].body)
        self.assertEqual([a.op for a in first.operands], ["OR","OR"])
        centers, square, inside, space = first.modifiers
        self.assertEqual([a.kind for a in centers.arguments], ["TIE","OCTAGONAL ONLY"])
        self.assertEqual((square.kind,inside.arguments[0].source_text), ("SQUARE","Mask"))
        self.assertEqual([x.source_text for x in first.constraints], [">= 1","< 5"])
        self.assertEqual([x.source_text for x in space.arguments], ["> Min","<= (Max+1)"])
        self.assertEqual([f.kind for f in second.modifiers], ["SPACE","NOT CONNECTED"])
        self.assertEqual(second.modifiers[1].source_text, "NOT\nCONNECTED")

    def test_statement_boundaries(self):
        a = "WITH NEIGHBOR A > 1 SPACE < 2"
        for sep in (" ", "\n"):
            for b in ("NOT WITH NEIGHBOR B == 2 SPACE <= 4", "WITH NEIGHBOR B C < 2 SPACE == 3"):
                rows = parse("R {\n"+a+sep+b+"\n}", strict=True).statements[0].body
                self.assertEqual([v.source_text for v in rows], [a,b])
        for b in ("B C WITH NEIGHBOR == 1 SPACE < 3", "Z OR Gate", "NOT CONNECTED::SRC", "EXTENTS A"):
            rows = parse("R {\n"+a+"\n"+b+"\n}", strict=True).statements[0].body
            self.assertEqual([v.source_text for v in rows], [a,b])
        chained = parse("X=("+a+") WITH NEIGHBOR Gate == 2 SPACE < 5", strict=True).statements[0].expression
        self.assertEqual((chained.operands[0].op,chained.operands[1].name), ("WITH NEIGHBOR","GATE"))

    def test_syntax_recovery(self):
        for rhs in ("WITH NEIGHBOR", "WITH NEIGHBOR A >= 1", "A NOT WITH NEIGHBOR SPACE < 2",
                    "A WITH NEIGHBOR B C > 1 SPACE < 2", "A WITH NEIGHBOR >= 1 SPACE",
                    "A WITH NEIGHBOR >= 1 SPACE < 2 SPACE < 3", "A WITH NEIGHBOR >= 1 SPACE < 2 SQUARE SQUARE",
                    "NOT WITH NEIGHBOR A >= 1 SPACE < 2 CENTERS REGION",
                    "NOT WITH NEIGHBOR A >= 1 SPACE < 2 CENTERS TIE",
                    "WITH NEIGHBOR A >= 1 SPACE < 2 CENTERS ORTHOGONAL"):
            tree, ds = parse_with_diagnostics("R {\nX="+rhs+"\nKeep=COPY A\n}")
            self.assertEqual([d.code for d in ds], ["parser.parse_error"],rhs)
            bad, keep = tree.statements[0].body
            self.assertIsInstance(bad,ast.ErrorNode)
            self.assertEqual(keep.name,"KEEP")

    def test_semantics_and_result_kinds(self):
        defs = "LAYER A 1\nLAYER B 2\nLAYER Both A B\nVARIABLE Dim 2\nE=ANGLE A == 0\n"
        for rhs, expected in (
                ("Both NOT WITH NEIGHBOR B <= Dim >= 1 SPACE < 3 >= 0 CENTERS ORTHOGONAL ONLY", None),
                ("0 WITH NEIGHBOR 1048575 == 0 SPACE == .5 SQUARE", None),
                ("A WITH NEIGHBOR B <= 3 SPACE == .5 INSIDE OF LAYER B", None),
                ("A WITH NEIGHBOR B > Dim SPACE <= 3 CENTERS REGION", None),
                ("1048576 WITH NEIGHBOR > 0 SPACE < 3", ("layer_number","1048576")),
                ("E WITH NEIGHBOR > 0 SPACE < 3", ("layer_kind","E")),
                ("A WITH NEIGHBOR == 1 SPACE < 3 INSIDE OF LAYER E", ("layer_kind","E")),
                ("A WITH NEIGHBOR == .5 SPACE < 3", ("count","== .5")),
                ("A WITH NEIGHBOR < 0 SPACE < 3", ("count","< 0")),
                ("A WITH NEIGHBOR >= -Dim SPACE < 3", ("count",">= -Dim")),
                ("A WITH NEIGHBOR > 0 SPACE < -Dim", ("distance","< -Dim")),
                ("A WITH NEIGHBOR > 0 SPACE < 0", ("distance","< 0")),
                ("A WITH NEIGHBOR > 0 SPACE != 2", ("space","!= 2")),
                ("A WITH NEIGHBOR > 0 SPACE >= Dim", ("space",">= Dim")),
                ("A WITH NEIGHBOR >= Dim < Dim SPACE == 2", ("interval","< Dim")),
                ("A WITH NEIGHBOR == 2 SPACE < Dim > Dim", ("interval","> Dim")),
                ("A WITH NEIGHBOR > 0 SPACE < 3 CONNECTED INSIDE OF LAYER B", ("mode","INSIDE OF LAYER B")),
                ("A WITH NEIGHBOR > 0 SPACE < 3 NOT CONNECTED CONNECTED", ("mode","CONNECTED"))):
            src = defs+"X="+rhs
            ds = validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],
                             [("semantic.neighbor."+expected[0],expected[1])] if expected else [],rhs)
        for mode in ("TIE","REGION"):
            src = defs+"Out=A WITH NEIGHBOR >= 1 SPACE <= 4 CENTERS "+mode+"\nY=WITH WIDTH Out < 2"
            ds = validate_svrf(src,strict=True,follow_includes=False).diagnostics
            self.assertEqual([d.code for d in ds], ["semantic.width.layer_kind"] if mode == "TIE" else [])
