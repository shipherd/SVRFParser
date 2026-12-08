import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class AnalyzeTests(unittest.TestCase):
    defs = "LAYER W 1\nLAYER M 2\nVARIABLE Limit 3\n"

    def deck(self, tail):
        return self.defs+"R {\nDFM ANALYZE "+tail+"\n}"

    def tree(self, source):
        root = parse(source, strict=True)
        self.assertTrue(root.structurally_equal(parse(SvrfPrinter().emit(root), strict=True)))
        return root

    def findings(self, s, strict=True):
        return [(d.code,d.severity,s[d.start_offset:d.end_offset]) for d in
                validate_svrf(s,strict=strict,follow_includes=False).diagnostics]

    def test_statistic_is_not_a_layer_even_with_one_function(self):
        for head, end in (("WINDOW 4\n",""),("", " BY CELL"),("", "\nINSIDE OF LAYER M CENTERED Limit")):
            s = self.deck("W "+head+"[ AREA(W) ]\n< Limit"+end)
            op, = self.tree(s).statements[-1].body
            self.assertEqual(([x.name for x in op.operands],op.constraints),(["W"],[]))
            formula, = (m for m in op.modifiers if isinstance(m,ast.AnalyzeFormula))
            self.assertEqual((formula.source_text,formula.expression.name,formula.expression.args[0].source_text),
                             ("[ AREA(W) ]\n< Limit","AREA","W"))
            self.assertEqual(formula.constraints[0].source_text,"< Limit")
            self.assertEqual(self.findings(s),[])

    def test_function_context_and_default_statistic(self):
        for value in ("! (AREA(W) < Limit) ? PERIMETER() : AREA()", "Custom(Limit, COUNT(M))",
                      "PERIMETERXP(M) / AREA(W)", "PROPERTY(W, MyLabel) + AREA(W)", "(-2) + (Limit ^ 2)"):
            s = self.deck('W M ['+value+'] >= (-3) < 10')
            op, = self.tree(s).statements[-1].body
            self.assertEqual([x.op for x in op.modifiers[0].constraints],[">=","<"])
            self.assertEqual(self.findings(s),[])
        s = self.deck('W M')
        op, = self.tree(s).statements[-1].body
        self.assertEqual((len(op.operands),op.constraints,op.modifiers),(2,[],[]))

    def test_reporting_and_boundary_ownership(self):
        s = self.deck('W ANNOTATE [tag="MiX"] COMMENT "first item"\nANNOTATE ["tag"=""] COMMENT second\n'
                      'RDB COORD DV DX ONLY reports/%_t_.db\nINSIDE OF (-2) (-3) 4 5 NUMWIN 2 3 OVERLAP 0 0.8')
        op, = self.tree(s).statements[-1].body
        a, first, b, second, rdb, rectangle, counts, overlap = op.modifiers
        self.assertEqual((a.name.value,a.value.value,b.name.value,b.value.value),("tag","MiX","tag",""))
        self.assertEqual([f.arguments[0].value for f in (first,second)],["first item","second"])
        self.assertEqual([flag.kind for flag in rdb.arguments[:-1]],["COORD","DV","DX","ONLY"])
        self.assertEqual((rdb.arguments[-1].value,rdb.arguments[-1].source_text),("reports/%_t_.db",)*2)
        self.assertEqual(([x.source_text for x in rectangle.arguments],counts.kind,overlap.kind),(["(-2)","(-3)","4","5"],"NUMWIN","OVERLAP"))
        self.assertEqual(self.findings(s),[])
        s=self.deck("W RDB dv/report.out INSIDE OF EXTENT WINDOW 5 BACKUP CENTERS STEP 2")
        self.assertFalse(self.findings(s))
        self.tree(s)

    def test_result_cell_lists_follow_control_flow_not_declaration_order(self):
        s=self.deck('W BY CELL ALLDEPTH NOHIER NOPSEUDO RESULT CELLS "Mixed" [PERIMETER(W)] > 0')
        op, = self.tree(s).statements[-1].body
        part = op.modifiers[0]
        self.assertEqual([x.kind for x in part.arguments],["ALLDEPTH","NOHIER","NOPSEUDO","RESULT CELLS"])
        self.assertEqual(self.findings(s),[("semantic.analyze.unknown_cell_list","error",'"Mixed"')])
        self.assertEqual(self.findings(s+'\nLAYOUT CELL LIST mixed "Q*"'),[])
        cond=s+'\n#IFDEF USE\nLAYOUT CELL LIST mixed "Q*"\n#ENDIF'
        self.assertEqual(self.findings(cond,False),[("semantic.analyze.conditional_cell_list","warning",'"Mixed"')])
        self.assertFalse(self.findings("#IFDEF USE\n"+s+'\n#ENDIF\n#IFDEF USE\nLAYOUT CELL LIST mixed "Q*"\n#ENDIF'))

    def test_measurement_inputs_and_scoped_static_values(self):
        for tail, code, site in (("W [COUNT()]","measurement","COUNT()"),("W [AREA(W,M)]","measurement","AREA(W,M)"),
            ("W [COUNT(M)]","measurement_layer","M"),("W [COUNT(W)] INSIDE OF LAYER W","boundary_input","W"),
            ("W [Limit] == 1 > 2","interval","> 2"),("W WINDOW Limit NUMWIN 0","dimension","0"),
            ("W NUMWIN 2 OVERLAP 1","dimension","1"),("W WINDOW 0.25","dimension","0.25"),
            ("W RDB DV DV file","duplicate","DV"),("W RDB ONLY a RDB b","duplicate","RDB b"),
            ("W CENTERS 1","requires","CENTERS 1"),("W STEP 1","requires","STEP 1"),
            ("W BY CELL WINDOW 4","partition","WINDOW 4"),("W WINDOW 4 STEP 2 NUMWIN 2","partition","NUMWIN 2"),
            ("W [1] [2]","duplicate","[2]"),("W INSIDE OF LAYER M CENTERED 0","dimension","0")):
            s=self.deck(tail)
            self.assertEqual(self.findings(s),[("semantic.analyze."+code,"error",site)],tail)
        s=self.defs+"Edge = W INSIDE EDGE M\nR { DFM ANALYZE Edge INSIDE OF LAYER Edge }"
        self.assertEqual(self.findings(s),[("semantic.analyze.boundary_layer","error","Edge")])
        s=self.deck("W NUMWIN Limit").replace("Limit 3","Limit 2.5")
        self.assertEqual(self.findings(s),[("semantic.analyze.dimension","error","Limit")])
        s=self.defs+"E = W INSIDE EDGE M\nErr = OFFGRID W 1\nR { DFM ANALYZE E Err [EWXP(Err) / LENGTHY(E)] }"
        self.assertFalse(self.findings(s))
        for name,code in (("LENGTH","measurement_kind"),("EC","measurement_kind"),("ANGLE","measurement"),("ECMIN","measurement")):
            s=self.deck("W ["+name+"(W)]")
            self.assertEqual(self.findings(s),[("semantic.analyze."+code,"error","W" if code.endswith("kind") else name+"(W)")])

    def test_recovery_keeps_the_next_definition(self):
        for tail in ("", "W []","W [AREA(W)", "W WINDOW", "W WINDOW 1 2 3","W > 1",
                     "W ANNOTATE [tag=no]","W INSIDE OF 1 2 3","W RDB DX","W DX","W BY CELL RESULT CELLS",
                     "W [COUNT(W,)]", "W [AREA(W,\n)]"):
            s=self.defs+"R {\nBroken = DFM ANALYZE "+tail+"\nKeep = W\nCOPY Keep\n}"
            with self.assertRaises(ParseError, msg=tail):
                parse(s,strict=True)
            root,ds=parse_with_diagnostics(s)
            self.assertTrue(ds,tail)
            items=root.statements[-1].body
            self.assertEqual((type(items[0]),items[-2].name,items[-1].op),(ast.ErrorNode,"KEEP","COPY"),tail)

    def test_field_boundary_preserves_an_independent_layer_operation(self):
        for tail in ("W WINDOW 4","W NUMWIN 2","W WINDOW 4 CENTERS","W WINDOW 4 STEP 2","W [AREA(W)] < 2"):
            src=self.deck(tail+"\nW AND M")
            grid, following=self.tree(src).statements[-1].body
            self.assertEqual((grid.op,following.op),("DFM ANALYZE","AND"))
        for tail in ("W WINDOW", "W COMMENT", "W RDB ONLY", "W INSIDE OF 0 1 2",
                     "W INSIDE OF LAYER", "W [1] <", "W INSIDE OF LAYER M CENTERED"):
            src=self.deck(tail+"\nW AND M")
            t,ds=parse_with_diagnostics(src)
            self.assertEqual(len(ds),1)
            error,following=t.statements[-1].body
            self.assertEqual((type(error),following.op),(ast.ErrorNode,"AND"))
        for tail in ("W INSIDE OF 0 1 2\nLimit", "W INSIDE OF LAYER\nM", "W [1] <\nLimit",
                     "W NUMWIN\nLimit", "W WINDOW 4\nLimit", "W [COUNT(\nW)]"):
            src=self.deck(tail+"\nW AND M")
            self.assertFalse(self.findings(src))
            analysis,following=self.tree(src).statements[-1].body
            self.assertEqual((analysis.op,following.op),("DFM ANALYZE","AND"))
        op,=self.tree(self.deck("W WINDOW 4 INSIDE M")).statements[-1].body
        self.assertEqual(op.op,"INSIDE")

    def test_partition_matrix(self):
        fields={"WINDOW":"WINDOW 4","NUMWIN":"NUMWIN 2","STEP":"STEP 1","BACKUP":"BACKUP",
                "CENTERS":"CENTERS","OVERLAP":"OVERLAP 0.25","BY CELL":"BY CELL"}
        needs={"STEP":"WINDOW","BACKUP":"WINDOW","CENTERS":"WINDOW","OVERLAP":"NUMWIN"}
        exclusive=({"WINDOW","BY CELL"},{"NUMWIN","BY CELL"},{"NUMWIN","STEP"},{"NUMWIN","BACKUP"})
        for mask in product((False,True),repeat=len(fields)):
            enabled=[k for k,on in zip(fields,mask) if on]
            for order in (enabled,enabled[::-1]):
                src=self.defs+"R { DFM ANALYZE W"
                expected=[]; prior=set()
                for k in order:
                    start=len(src)+1;src+=" "+fields[k]
                    if k in needs and needs[k] not in enabled:
                        expected.append(("semantic.analyze.requires",start,len(src)))
                    if any(k in pair and (pair-{k}) <= prior for pair in exclusive):
                        expected.append(("semantic.analyze.partition",start,len(src)))
                    prior.add(k)
                ds=validate_svrf(src+" }",strict=True,follow_includes=False).diagnostics
                self.assertEqual(sorted((d.code,d.start_offset,d.end_offset) for d in ds), sorted(expected), order)

    def test_measurement_matrix(self):
        prefix = self.defs + "E = W INSIDE EDGE M\nErr = OFFGRID W 1\nR { DFM ANALYZE W E Err ["
        # Columns are omitted, polygon, edge, error, unlisted layer, and two arguments.
        groups = (
            ("AREA",                      ("", "", "kind", "", "layer", "call")),
            ("PERIMETER",                 ("", "", "kind", "kind", "layer", "call")),
            ("COUNT",                     ("call", "", "", "", "layer", "call")),
            ("PERIMETERX PERIMETERY PERIMETERXP PERIMETERYP",
                                          ("call", "", "kind", "kind", "layer", "call")),
            ("LENGTH LENGTHX LENGTHY LENGTHXP LENGTHYP",
                                          ("call", "kind", "", "kind", "layer", "call")),
            ("EC ECX ECY ECXP ECYP EW EWX EWY EWXP EWYP EWP",
                                          ("call", "kind", "kind", "", "layer", "call")),
            ("ANGLE ECBEGIN ECEND ECMIN ECMAX", ("call",) * 6),
        )
        codes = {"call": "measurement", "kind": "measurement_kind", "layer": "measurement_layer"}
        for names, expected in groups:
            for name in names.split():
                for arg, finding in zip(("", "W", "E", "Err", "M", "W,E"), expected):
                    call = f"{name}({arg})"
                    src = prefix + call + "] }"
                    site = call if finding == "call" else arg
                    want = [("semantic.analyze." + codes[finding], "error", site)] if finding else []
                    self.assertEqual(self.findings(src), want, call)
