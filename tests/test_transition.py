import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.printer import SvrfPrinter


LAYERS = "LAYER A 1\nLAYER B 2\nLAYER V 3\nLAYER W 4\n"
SPEC = "DFM SPEC VIA vSpec VIASHAPE 1 ENC1 0 ENC2 0"
HEAD = "X = DFM TRANSITION A B V "
MODERN = "USEVIAS vSpec SPACE1 1 SPACE2 2 SPACE3 3"
LEGACY = "SPACE1 1 SPACE2 2 SPACE3 3 ENC1 0 1 ENC2 0 SIZE3 1"


class TransitionTests(unittest.TestCase):
    def tree(self,source):
        tree = parse(source,strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
        return tree

    def strict(self,source,expected,strict=True):
        ds = validate_svrf(source,strict=strict,follow_includes=False).diagnostics
        self.assertCountEqual([(d.code,source[d.start_offset:d.end_offset]) for d in ds],expected)
        return ds

    def test_named_and_legacy_fields(self):
        for sep in (" ","\n","\r\n"):
            for fields in [
                ("NODAL",'USEVIAS vSpec "MiX.ed" Ns::via',"SPACE1 1","SPACE2 2","SPACE3 3","OUTPUT3"),
                ("ENC2 0","SPACE3 1","SPACE1 2","ENC1 0 (D + 1)","SIZE3 1","SPACE2 3","START >= 1 < 3"),
            ]:
                src=HEAD+sep.join(fields)+"\nTail { COPY X }"
                op=self.tree(src).statements[0].expression
                self.assertEqual([x.source_text for x in op.operands],["A","B","V"])
                self.assertEqual([x.source_text for x in op.modifiers],list(fields))
                self.assertEqual(op.constraints,[])
                if fields[0]=="NODAL":
                    self.assertEqual([x.value for x in op.modifiers[1].arguments],["vSpec","MiX.ed","Ns::via"])
                else:
                    self.assertEqual([x.op for x in op.modifiers[-1].arguments],[">=","<"])

    def test_nested_tables_and_numeric_boundaries(self):
        metal="METALSPACE HORIZ 1 -2 3 FSPACE 4 5 2 -1 3 VERT 4 0 6 FSPACE 7 8"
        s1="SPACE1 1 "+metal+" ENDTOEND 1 2 3 4 5 6 ENDTOLINE 1 2 3 DENSELINEEND 1 2 3 4 5 6 EUCLIDIAN"
        s3="SPACE3 RECT 1 2 SQUARE 3 DBLSPACE 2 VIASPACE -2 1 0 2"
        width="WIDTHENC1 RANGE 1 2 GOOD 1 2 3 4 GOOD 2 3 4 5 RANGE 2 GOOD 0 1 2 3"
        s=LAYERS+SPEC+"\n"+HEAD+"USEVIAS vSpec "+s1+" SPACE2 2 "+s3+" "+width+" DOUBLEVIAS LESSENC1 LESSENC2 NODUPLICATE"
        self.strict(s,[])
        op=self.tree(s).statements[-1].expression
        self.assertEqual([x.source_text for x in op.modifiers],[ "USEVIAS vSpec",s1,"SPACE2 2",s3,width,
                                                                "DOUBLEVIAS LESSENC1 LESSENC2 NODUPLICATE"])
        table=op.modifiers[1].arguments[1]
        self.assertEqual(table.source_text,metal)
        self.assertEqual([x.kind for x in table.arguments],["HORIZ","VERT"])
        rows=table.arguments[0].arguments
        self.assertEqual([(r.kind,r.source_text) for r in rows],[(None,"1 -2 3 FSPACE 4 5"),(None,"2 -1 3")])
        self.assertEqual([x.source_text for x in rows[0].arguments],["1","-2","3","FSPACE 4 5"])
        self.assertEqual([x.source_text for x in op.modifiers[3].arguments[-1].arguments],["-2 1","0 2"])
        self.assertEqual([[x.kind for x in r.arguments if isinstance(x,ast.TransitionClause)]
                          for r in op.modifiers[4].arguments],[["GOOD","GOOD"],["GOOD"]])

    def test_option_shapes(self):
        fields=("SPECWIDTH1 1 3 0","SPECWIDTH2 HORIZ 1 2 0 VERT 3 0","DPNOTCH1 1 2","DPNOTCH2 1 2",
                "DPEND1 1 2 3","DPEND2 1 2 3","VIAENC1 W GOOD 0 1 2 3","VIAENC2 W GOOD 0 1 2 3",
                "WIDTHENC2 RANGE 0 GOOD 1 2 3 4","MINEDGE1 1","MINEDGE2 2","CORNER1 1 2","CORNER2 1 2",
                "SHORTEDGE1 1","SHORTEDGE2 2","FORBIDDENPITCH1 SINGLE 1 2 3","FORBIDDENPITCH2 DOUBLE 1 2 3",
                "CORNERENC2 1 2 3 4","CORNERENCBELOW W 1 2 3 4","ADJACENTEDGE1 1 2","ADJACENTEDGE2 1 2 3 4",
                "ADJACENTEND1 1 2 3 4","ADJACENTEND2 1 2","EDGEWITHADJACENT1 1 2 3","EDGEWITHADJACENT2 1 2 3",
                "MINENCAREA1 1 MOVE","MINENCAREA2 1 FILL","VIAMSPACE V A B 1 2 3","INNERVERTEX1 1 2 3 4",
                "INNERVERTEX2 PROJECT 1 IVCORNER 2 IVENCL 3","INNERVERTEXBELOW W PROJECT 1 IVCORNER 2 IVENCL 3",
                "OUTERVERTEX1 1 2 3 4","OUTERVERTEX2 1 2 3 4","CORNERKEEPOUT1 1 2","CORNERKEEPOUT2 1 2",
                "WITHMETAL1 1 2 3 4","WITHMETAL2 1 2 3 4","FOLLOW2","COVERVIAS","USESHAPES")
        s=LAYERS+SPEC+"\n"+HEAD+MODERN.replace("SPACE3 3","SPACE3 EUCLIDIAN 3")+"\n"+"\n".join(fields)
        self.strict(s,[])
        self.assertEqual([x.source_text for x in self.tree(s).statements[-1].expression.modifiers[4:]],list(fields))

    def test_report_and_outer_operation_boundaries(self):
        reports=("RDB ONLY Mixed_%_t_.db MAXIMUM ALL NOEMPTY WINDOW 3 4 STEP 1 2 INSIDE OF LAYER W",
                 'RDB "report db" MAXIMUM 0 BY CELL NOPSEUDO',"RDB db WINDOW 3 STEP 1 INSIDE OF EXTENT",
                 "RDB db INSIDE OF 1 2 3 4")
        for report in reports:
            s=LAYERS+HEAD+LEGACY+" "+report+"\nLAYER Z 5"
            self.strict(s,[])
            op=self.tree(s).statements[-2].expression
            self.assertEqual(op.modifiers[-1].source_text,report)
            self.assertEqual(op.modifiers[-1].arguments[0 if "ONLY" not in report else 1].value,
                             "Mixed_%_t_.db" if "ONLY" in report else "report db" if '"' in report else "db")
        s=HEAD+LEGACY+" RDB db INSIDE A\nA INSIDE B\nBY = COPY V"
        t=self.tree(s)
        self.assertEqual([x.op for x in (t.statements[0].expression,t.statements[1])],["INSIDE","INSIDE"])
        self.assertEqual(t.statements[0].expression.left.modifiers[-1].source_text,"RDB db")
        self.assertEqual(t.statements[2].name,"BY")

    def test_statically_invalid_options_and_operands(self):
        cases=[
            ("OUTPUT1 OUTPUT3","option","OUTPUT3"),("FOLLOW2 FOLLOW1","option","FOLLOW1"),
            ("DOUBLEVIAS COVERVIAS","option","COVERVIAS"),("OUTPUT1 RDB ONLY db","option","RDB ONLY db"),
            ("RDB db WINDOW 1 BY CELL","option","RDB db WINDOW 1 BY CELL"),
            ("RDB db MAXIMUM 1.5","maximum","1.5"),("SIZE3 2","variant","SIZE3 2"),
            ("MINEDGE2 gap","dimension","gap"),("START > 3 <= 2","interval","<= 2"),
            ("WIDTHENC1 RANGE 1 4 GOOD 0 1 2 3 RANGE 3 GOOD 1 2 3 4","range","RANGE 3 GOOD 1 2 3 4"),
            ("WIDTHENC1 RANGE -1 1 GOOD 0 1 2 3","range","RANGE -1 1 GOOD 0 1 2 3"),
            ("VIAENC1 V GOOD 0 1 2 3","layer","V"),
            ("VIAENC2 E GOOD 0 1 2 3","layer_kind","E"),
        ]
        base=LAYERS+SPEC+"\nVARIABLE gap 0\nE = A INSIDE EDGE B\n"
        for extra,k,site in cases:
            with self.subTest(option=extra):
                self.strict(base+HEAD+MODERN+" "+extra,[("semantic.transition."+k,site)])
        for replacement,k,site in (("SPACE3 1 RECT 1","option","SPACE3 1 RECT 1"),
                                   ("SPACE3 EUCLIDIAN 0","dimension","0"),("SPACE3 SQUARE -2","dimension","-2")):
            self.strict(base+HEAD+MODERN.replace("SPACE3 3",replacement),[("semantic.transition."+k,site)])
        self.strict(base+HEAD.replace("A B V","A A V")+LEGACY,[("semantic.transition.layer","A")])
        self.strict(base+HEAD+MODERN.replace("SPACE1 1","SPACE1 1 METALSPACE 1 2 3 FSPACE 2 2"),
                    [("semantic.transition.range","FSPACE 2 2")])

    def test_via_spec_scope_and_kind(self):
        use=HEAD+MODERN
        self.strict(LAYERS+use+"\n"+SPEC,[])
        self.strict(LAYERS+"LAYER vSpec 5\n"+use,[("semantic.transition.unknown_spec","vSpec")])
        gated=LAYERS+"#IFDEF WHICH\n"+SPEC+"\n#ENDIF\n"+use
        for strict in (False,True):
            ds=self.strict(gated,[("semantic.transition.conditional_spec","vSpec")],strict)
            self.assertEqual(ds[0].severity,"error" if strict else "warning")
        self.strict(LAYERS+"#IFDEF WHICH\n"+SPEC+"\n"+use+"\n#ENDIF",[])
        self.strict(LAYERS+'DMACRO build viaArg {\n'+use.replace("vSpec","viaArg")+'\n}',[])

    def test_malformed_transition_keeps_next_statement(self):
        for tail in ("USEVIAS SPACE1 1","SPACE1 1","SPACE1 1 METALSPACE 1 2","SPACE1 1 FSPACE 2 3",
                     MODERN+" RANGE 0 1",MODERN+" ADJACENTEND1 1 2 3",MODERN+" RDB ONLY",
                     MODERN+" BOGUS",MODERN+" START",MODERN+" WIDTHENC1 RANGE 0 2"):
            s=HEAD+tail+"\nTail = COPY A"
            with self.subTest(tail=tail):
                t,ds=parse_with_diagnostics(s)
                self.assertTrue(ds)
                self.assertIsInstance(t.statements[0],ast.ErrorNode)
                self.assertEqual(t.statements[-1].name,"TAIL")

    def test_incomplete_via_declaration_preserves_neighbor(self):
        for last in ("VIASHAPE","VIASHAPE 1 ENC1","VIASHAPE 1 ENC1 0 ENC2","VIASHAPE 1 ENC1 0"):
            for tail,typ in ((SPEC,ast.DfmSpec),("Tail = COPY A",ast.LayerAssignment),
                             ("A AND B",ast.BinaryOp),("LAYER W 4",ast.LayerDef)):
                s="DFM SPEC VIA broken "+last+"\n"+tail
                t,ds=parse_with_diagnostics(s)
                self.assertEqual(len(ds),1)
                self.assertEqual([type(x) for x in t.statements],[ast.ErrorNode,typ])
                self.assertEqual(t.statements[-1].source_text,tail)
