import unittest

from svrf_parser import parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class PathAndArrayTests(unittest.TestCase):
    def checked(self, src):
        tree = parse(src, strict=True)
        rendered = SvrfPrinter().emit(tree)
        self.assertTrue(tree.structurally_equal(parse(rendered, strict=True)), rendered)
        return tree.statements

    def diagnostic(self, src, expected, site):
        for strict in (False, True):
            errors = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
            self.assertEqual([(e.code, e.severity, src[e.start_offset:e.end_offset]) for e in errors],
                             [(expected, "error", site)])

    def test_path_break_names_are_ordered_scoped_literals(self):
        for sep in (" ", "\n"):
            rhs = sep.join(("PATHCHK", "!", "GROUND", "||", "POWER", "BREAKNAME", 'Top?Net', '"C one"',
                            "(", "?A", '"P o rt"', ")", "c2(B)", '"PORTS"'))
            x, after = self.checked("X = "+rhs+"\nBREAKNAME:After { COPY T }")
            op = x.expression
            self.assertEqual((op.source_text,after.name),(rhs,"BREAKNAME:AFTER"))
            a,grp,b,tail = op.modifiers[0].arguments
            self.assertEqual((a.value,grp.cell.value,[n.value for n in grp.nets],b.cell.value,b.nets[0].value,tail.value),
                             ("Top?Net","C one",["?A","P o rt"],"c2","B","PORTS"))
            self.assertEqual([n.source_text for n in grp.nets],["?A",'"P o rt"'])
            self.assertEqual(b.source_text,"c2(B)")
            out = SvrfPrinter().emit(op)
            self.assertIn("!GROUND || POWER",out)
            self.assertIn('"c2"("B")',out)
            self.assertFalse(validate_svrf("X = "+rhs,strict=True,follow_includes=False).diagnostics)

    def test_path_condition_report_and_option_ownership(self):
        for sep in (" ", "\n"):
            fields = ("PATHCHK","POWER","&&","!","GROUND","Wire","PRINT","POLYGONS","$"+"{Dir}/MiX.rdb",
                      "BY","LAYER","BY","CELL","PRINT","NETS",'"Other file"',"PORTS","ALSO","NOFLOAT",
                      "BREAK","FILTERED","EXCLUDE","UNUSED","EXCLUDE","SUPPLY","POWERNAME","vD?","GROUNDNAME","gN")
            src="LAYER Wire 1\nCONNECT Wire\nX = "+sep.join(fields)
            op=self.checked(src)[-1].expression
            self.assertEqual(op.operands[1].name,"WIRE")
            self.assertEqual([f.kind for f in op.modifiers],["PRINT POLYGONS","PRINT NETS","PORTS ALSO","NOFLOAT",
                "BREAK FILTERED","EXCLUDE UNUSED","EXCLUDE SUPPLY","POWERNAME","GROUNDNAME"])
            dest,by_layer,by_cell = op.modifiers[0].arguments
            self.assertEqual((dest.value,by_layer.kind,by_cell.kind),("$"+"{Dir}/MiX.rdb","BY LAYER","BY CELL"))
            self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        rule, = self.checked("R {\nPATHCHK ! LABELED LABELNAME %_p_\nOther AND L\n}")
        self.assertEqual([n.op for n in rule.body],["PATHCHK","AND"])
        self.assertEqual(rule.body[0].modifiers[0].arguments[0].value,"%_p_")
        self.assertFalse(validate_svrf("DMACRO X Flag { PATHCHK Flag POWERNAME N }",strict=True).diagnostics)

    def test_path_semantic_restrictions(self):
        for tail,code,site in (
            ("GARBAGE","condition","GARBAGE"),("LABELED && POWER","condition","LABELED && POWER"),
            ("!GROUND && !POWER EXCLUDE SUPPLY","flag_option","EXCLUDE SUPPLY"),
            ("LABELED POWERNAME n","flag_option","POWERNAME n"), ("POWER LABELNAME n","flag_option","LABELNAME n"),
            ("GROUND BREAKNAME Cell?(Net)","cell","Cell?"), ("POWER POWERNAME Name NOFLOAT","order","NOFLOAT"),
            ('GROUND PRINT POLYGONS "r" BY CELL FLAT',"print","FLAT"), ('POWER PRINT NETS r BY LAYER',"print","BY LAYER"),
            ('GROUND PRINT POLYGONS "r" BY CELL FLAT BY LAYER',"print","FLAT"),
            ("GROUND NOFLOAT NOFLOAT","option","NOFLOAT")):
            with self.subTest(tail=tail):
                self.diagnostic("X = PATHCHK "+tail,"semantic.pathchk."+code,site)

    def test_array_regions_own_each_axis_and_direction(self):
        for direction,spacing in (("HORIZONTAL","STEPX"),("VERTICAL","STEPY")):
            for sep in (" ","\n"):
                rhs=sep.join(("DFM","ARRAY","REGION","(A OR B)","EXACT",direction,"ONLY",
                    "SIZEX",">=","0.25","<","1","SIZEY","==","Width",spacing,">","(Width + 1)"))
                assign,after=self.checked("X = "+rhs+"\nEXACT = B")
                op=assign.expression
                self.assertEqual((op.op,op.source_text,op.operands[0].op,after.name),("DFM ARRAY REGION",rhs,"OR","EXACT"))
                self.assertEqual([f.kind for f in op.modifiers],["EXACT",direction+" ONLY","SIZEX","SIZEY",spacing])
                self.assertEqual([(c.op,c.value.source_text) for c in op.modifiers[2].arguments],[(">=","0.25"),("<","1")])
                self.assertEqual(op.modifiers[4].arguments[0].value.source_text,"(Width + 1)")
                src="LAYER A 1\nLAYER B 2\nVARIABLE Width 4\nX = "+rhs
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        r,=self.checked("R {\nDFM ARRAY REGION A\nEXACT AND Other\n}")
        self.assertEqual([v.op for v in r.body],["DFM ARRAY REGION","AND"])
        for prefix, following in (("DFM","ARRAY:After"),("DFM ARRAY","REGION:After")):
            assign, rule = self.checked("X = "+prefix+"\n"+following+" { COPY A }")
            self.assertEqual((assign.expression.op,rule.name),(prefix,following.upper()))

    def test_array_constraint_and_direction_errors(self):
        for tail,code,site in (("HORIZONTAL ONLY VERTICAL ONLY","option","VERTICAL ONLY"),
            ("VERTICAL ONLY STEPX > 1","axis","STEPX > 1"),("STEPY < 1 HORIZONTAL ONLY","axis","STEPY < 1"),
            ("SIZEX != 2","comparison","!= 2"),("SIZEY < 0","value","0"),("STEPX >= (2 - 3)","value","(2 - 3)"),
            ("SIZEX < 1 <= 4","interval","<= 4"),("SIZEY < 5 >= 6","interval",">= 6"),
            ("SIZEX >= 1 < 5 < 6","interval","< 6"),("EXACT EXACT","option","EXACT")):
            with self.subTest(tail=tail):
                self.diagnostic("LAYER A 1\nX = DFM ARRAY REGION A "+tail,"semantic.array_region."+code,site)
        for interval in ("< 5 >= 1", "<= 0", ">= 0 <= 0", "> 0"):
            self.assertFalse(validate_svrf("LAYER A 1\nX = DFM ARRAY REGION A SIZEX "+interval,strict=True).diagnostics)

    def test_malformed_syntax_does_not_consume_the_next_definition(self):
        for rhs in ("DFM ARRAY REGION","DFM ARRAY REGION A HORIZONTAL","DFM ARRAY REGION A SIZEY",
                    "DFM ARRAY REGION A STEPX >","PATHCHK POWER &&","PATHCHK GROUND BREAKNAME Cell()",
                    "PATHCHK GROUND BREAKNAME Cell(A","PATHCHK POWER POWERNAME","PATHCHK GROUND PRINT NETS",
                    "PATHCHK GROUND PRINT POLYGONS out BY","PATHCHK GROUND PORTS","PATHCHK GROUND EXCLUDE"):
            with self.subTest(rhs=rhs):
                src="R {\nX = "+rhs+"\nNEXT = Z\n}"
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                tree,ds=parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[0].body[-1].name,"NEXT")
