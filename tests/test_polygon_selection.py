"""One-layer area and hole selections own their fields, not scalar measurements."""
from itertools import permutations
import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


class PolygonSelectionTests(unittest.TestCase):
    def test_field_order_and_spans(self):
        for op in ("HOLES", "DONUT", "NOT DONUT", "AREA", "NOT AREA", "VERTEX", "PERIMETER"):
            options = ("INNER", "SINGULAR ALSO") if op == "HOLES" else ()
            forms = [sep.join(p) for p in permutations((op, "Wire", "< Hi >= Lo", *options)) for sep in (" ", "\n")]
            src = "\n".join("R"+str(i)+" {\nSel = "+f+"\n}" for i, f in enumerate(forms))
            tree = parse(src, strict=True)
            for block, rhs in zip(tree.statements, forms, strict=True):
                stmt, = block.body
                n = stmt.expression
                layer, = n.operands
                self.assertEqual((type(n), n.op, n.source_text, layer.name, layer.source_text),
                                 (ast.DRCOp, op, rhs, "WIRE", "Wire"))
                self.assertEqual([(c.op, c.value.name, c.source_text) for c in n.constraints],
                                 [("<", "HI", "< Hi"), (">=", "LO", ">= Lo")])
                self.assertEqual([f.kind for f in n.modifiers], sorted(options, key=rhs.index))
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_unassigned_and_statement_boundaries(self):
        for wrapper in ("{}", "R {{\n{}\n}}", "DMACRO F {{\n{}\n}}"):
            for rhs in ("> 1\nWire\nNOT AREA", "EMPTY\nHOLES\nWire", "Wire\nNOT DONUT", "< 3\nAREA Wire",
                        "VERTEX\n<= 13\nWire", ">= 2\nWire\nPERIM"):
                src = wrapper.format(rhs)+"\nKeep=COPY Wire"
                first, keep = parse(src, strict=True).statements
                n = first if wrapper == "{}" else first.body[0]
                self.assertEqual((n.source_text, keep.name), (rhs, "KEEP"))
        for first, second, sep in (("HOLES A", "NOT DONUT B", " "), ("AREA A > 1", "HOLES B", "\n"),
                                   ("HOLES A INNER", "EMPTY INTERACT B", "\n"),
                                   ("Wire DONUT", "Gate NOT AREA < 4", "\n"),
                                   ("HOLES Mask", "EMPTY=COPY Wire", "\n")):
            rows = parse("R {\n"+first+sep+second+"\n}", strict=True).statements[0].body
            self.assertEqual([r.source_text for r in rows], [first, second])

    def test_typed_options_and_scalar_disambiguation(self):
        src = ("Out=HoLeS (A OR B) sInGuLaR\r\nAlSo PrEcIsE\r\n"
               'Y=HOLES "Inner" EMPTY INNER\nZ=DONUT EMPTY::Wire\n'
               "V=AREA(Wire)\nW=AREA()\nK=NOT (AREA(Wire))\n"
               "N=Wire NOT AREA <= (Dim+1)\nQ=NET AREA RATIO Wire > 2\nT=AREA::Metal")
        tree = parse(src, strict=True)
        a,b,c,v,w,k,n,q,t = [s.expression for s in tree.statements]
        flag, = a.modifiers
        child, = flag.arguments
        self.assertEqual((a.operands[0].op,flag.kind,flag.source_text,child.kind,child.source_text),
                         ("OR","SINGULAR ALSO","sInGuLaR\r\nAlSo PrEcIsE","PRECISE","PrEcIsE"))
        self.assertEqual((b.operands[0].value,[f.kind for f in b.modifiers],c.operands[0].name),
                         ("Inner",["EMPTY","INNER"],"EMPTY::WIRE"))
        self.assertEqual((type(v),v.op,type(w),k.op,type(k.operand)), (ast.UnaryOp,"AREA",ast.FuncCall,"NOT",ast.UnaryOp))
        self.assertEqual((n.op,n.constraints[0].value.op,q.op,t.name), ("NOT AREA","+","NET AREA RATIO","AREA::METAL"))
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_previous_interaction_owns_its_count(self):
        base = "Wire INTERACT (Mask WITH WIDTH == Dim) == 1"
        for rhs in ("AREA Gate <= Limit", "NOT AREA Gate >= .5", "DONUT Gate", "HOLES Gate INNER",
                    "VERTEX Gate <= 8", "PERIM Gate < .25"):
            src = "R {\nSelected="+base+"\n"+rhs+"\n}"
            tree = parse(src, strict=True)
            sel, following = tree.statements[0].body
            x = sel.expression
            count, = x.constraints
            self.assertEqual((type(x),x.expr.op,x.source_text,count.op,count.value.source_text),
                             (ast.ConstrainedExpr,"INTERACT",base,"==","1"))
            self.assertEqual((following.source_text,following.operands[0].name), (rhs,"GATE"))
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))

    def test_errors_recover_at_next_assignment(self):
        for rhs in ("HOLES", "DONUT", "NOT AREA Wire", "AREA Wire", "HOLES A INNER INNER",
                    "HOLES A ALSO", "HOLES A SINGULAR", "HOLES A PRECISE", "DONUT A EMPTY",
                    "AREA Wire < 1 INNER", "HOLES A B", "(HOLES A TEXT)", "(DONUT A RDB)",
                    "(AREA A > 1 EXCLUDE)", "VERTEX Wire", "VERTEX(Wire)", "VERTEX()", "VERTEX >= 4",
                    "PERIMETER Wire", "PERIMETER (Wire)", "PERIMETER Wire <=", "VERTEX Wire <= 4 EMPTY"):
            src = "R {\nX="+rhs+"\nKeep=COPY Wire\n}"
            tree, ds = parse_with_diagnostics(src)
            self.assertEqual([d.code for d in ds], ["parser.parse_error"], rhs)
            bad, keep = tree.statements[0].body
            self.assertIsInstance(bad, ast.ErrorNode)
            if rhs=="VERTEX()":
                self.assertIn("VERTEX requires an input layer",ds[0].message)
                self.assertEqual(src[ds[0].start_offset:ds[0].end_offset], "(")
            self.assertEqual(keep.name, "KEEP")
            self.assertTrue(validate_svrf(src, strict=True, follow_includes=False).diagnostics)

    def test_domains_types_and_qualifier_conflicts(self):
        defs = "LAYER A 1\nLAYER B 3\nLAYER Both A B\nVARIABLE Dim 2\nE=ANGLE A == 0\n"
        for rhs, expected in (
                ("HOLES 0 SINGULAR ALSO PRECISE", None), ("NOT DONUT 1048575 <= 0", None),
                ("NOT AREA Both < Dim >= .5", None), ("HOLES A <= .5 EMPTY INNER SINGULAR ALSO", None),
                ("DONUT A != 0", None), ("AREA A == 0", None), ("HOLES A > .5", None),
                ("NOT DONUT 1048576", ("layer_number","1048576")), ("HOLES E", ("layer_kind","E")),
                ("DONUT A < 0", ("count","< 0")), ("NOT DONUT A == .5", ("count","== .5")),
                ("AREA A >= -Dim", ("area",">= -Dim")), ("HOLES A < 0", ("area","< 0")),
                ("AREA A >= Dim < Dim", ("interval","< Dim")), ("DONUT A > 2 > 3", ("interval","> 3")),
                ("HOLES A > .5 SINGULAR ALSO PRECISE", ("precise","PRECISE")),
                ("HOLES A SINGULAR ALSO PRECISE EMPTY", ("precise","PRECISE")),
                ("HOLES INNER A SINGULAR ALSO PRECISE", ("precise","PRECISE")),
                ("VERTEX Both <= Dim >= 0", None), ("PERIMETER Both >= .25 < Dim", None),
                ("VERTEX Edges::Unknown > 2", None), ("VERTEX 1048575 != 2", None),
                ("VERTEX E < 4", ("layer_kind","E")), ("PERIMETER E >= 0", ("layer_kind","E")),
                ("VERTEX A == .5", ("count","== .5")), ("VERTEX A >= -Dim", ("count",">= -Dim")),
                ("VERTEX A < 0", ("count","< 0")), ("PERIM A < 0", ("perimeter","< 0")),
                ("PERIM A == -Dim", ("perimeter","== -Dim")), ("VERTEX A <= 2 <= 3", ("interval","<= 3")),
                ("PERIM A < 1 >= 1", ("interval",">= 1")), ("PERIMETER 1048576 == 0", ("layer_number","1048576"))):
            src = defs+"X="+rhs
            ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
            self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                             [("semantic.polygon_selection."+expected[0], expected[1])] if expected else [], rhs)

    def test_merge_state(self):
        def check(src, expected):
            ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
            self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds], expected)
        defs = "LAYER A 1\nU=DFM COPY A REGION UNMERGED\n"
        for op in ("HOLES {}", "DONUT {}", "{} NOT DONUT", "AREA {} > 1", "{} NOT AREA < 2",
                   "VERTEX <= 4 {}", "{} PERIMETER < .75"):
            for layer in ("A","U"):
                src = defs+"S="+op.format(layer)+"\nAlias=COPY S\nX=DFM PROPERTY MERGE Alias"
                check(src, [("semantic.property.unmerged","Alias")] if op.startswith("HOLES") or layer=="A" else [])
        check(defs+"#IFDEF Mode\nS=DONUT A\n#ELSE\nS=DONUT U\n#ENDIF\nX=DFM PROPERTY MERGE S", [])

    def test_compound_inputs_and_reserved_spellings(self):
        for rhs, op, layer, limit in (
                ("<= 4 (HOLES Gate) VERTEX", "VERTEX", "(HOLES Gate)", "4"),
                (">= 1 (AREA Gate > .5) VERTEX", "VERTEX", "(AREA Gate > .5)", "1"),
                ("<= 2 (VERTEX Gate == 5) PERIMETER", "PERIMETER", "(VERTEX Gate == 5)", "2"),
                ("<= 8 VERTEX::Wire VERTEX", "VERTEX", "VERTEX::Wire", "8"),
                ("< Case::VERTEX Tech::PERIMETER PERIM", "PERIMETER", "Tech::PERIMETER", "Case::VERTEX"),
                ('>= 3 "VERTEX" VERTEX', "VERTEX", '"VERTEX"', "3"),
                ("PERIMETER (COPY Wire) > .5", "PERIMETER","(COPY Wire)", ".5"),
                ("VERTEX (-1) == 2", "VERTEX", "(-1)", "2")):
            tree = parse("X="+rhs, strict=True)
            n, = [s.expression for s in tree.statements]
            self.assertEqual((n.op,n.source_text,n.operands[0].source_text,n.constraints[0].value.source_text),
                             (op,rhs,layer,limit))
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)), rhs)

    def test_scalar_perimeter_and_boolean_not(self):
        src = ("LAYER Wire 1\nLAYER Gate 2\nA=PERIMETER(Wire)\nB=PERIMETER()\nC=NOT (PERIMETER(Wire))\n"
               "F=DFM PROPERTY Wire [Score=PERIMETER(Wire)]\nQ=Wire NOT (VERTEX Gate > 4)\n"
               "N=NOT (PERIM Gate <= .25)\nD=NET AREA RATIO Wire PERIMETER ONLY > 1")
        tree=parse(src,strict=True)
        a,b,c,f,q,n,d=[s.expression for s in tree.statements[2:]]
        self.assertEqual((type(a),a.op,type(b),b.name,c.operand.op),
                         (ast.UnaryOp,"PERIMETER",ast.FuncCall,"PERIMETER","PERIMETER"))
        self.assertEqual((f.modifiers[0].expression.name,q.op,q.right.op,n.op,n.operand.op,d.op),
                         ("PERIMETER","NOT","VERTEX","NOT","PERIMETER","NET AREA RATIO"))
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))

    def test_length_selected_edges_are_not_polygons(self):
        defs="LAYER Wire 1\nEd=ANGLE Wire == 0\n"
        for source in ("LENGTH Wire > 1","Ed LENGTH <= 3","NOT LENGTH Wire > 1","PATH LENGTH Ed < 4"):
            for operation in ("VERTEX S >= 3", "PERIMETER S < .5"):
                src=defs+"S="+source+"\nX="+operation
                ds=validate_svrf(src,strict=True,follow_includes=False).diagnostics
                self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],
                                 [("semantic.polygon_selection.layer_kind","S")], src)
        guarded=defs+"#IFDEF Mode\nS=LENGTH Wire > 1\n#ELSE\nS=HOLES Wire\n#ENDIF\nX=VERTEX S >= 3"
        self.assertFalse(validate_svrf(guarded,strict=True,follow_includes=False).diagnostics)
        formula=defs+"F=DFM PROPERTY Wire [Value=PERIMETER(Wire)]\nX=PERIMETER F > .25"
        self.assertFalse(validate_svrf(formula,strict=True,follow_includes=False).diagnostics)
