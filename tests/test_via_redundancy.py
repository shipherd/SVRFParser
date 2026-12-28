import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from svrf_parser import parse, parse_with_diagnostics, validate_svrf, validate_svrf_file
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


BASE = "DFM REDUNDANT VIAS"
COUNT = BASE + " COUNT"
NEG = "DFM NON REDUNDANT VIAS"
SPEC = 'DFM SPEC VIA REDUNDANCY COUNT "Mix" TARGET V CONNECTIVITY A _TARGET_ B END CONNECTIVITY\n'
VRA = "DFM SPEC VIA REDUNDANCY Mix CONNECTIVITY A V B ; END CONNECTIVITY\n"
LAYERS = "LAYER A 1\nLAYER B 2\nLAYER V 3\nCONNECT A B BY V\n"
USE = 'Out = DFM REDUNDANT VIAS COUNT "mIx" >= 0\n'


class ViaRedundancyTests(unittest.TestCase):
    def checked(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree.statements

    @staticmethod
    def issues(src, strict=True):
        return validate_svrf(src, strict=strict, follow_includes=False).diagnostics

    def test_count_owns_its_spec_bounds_and_report_not_the_next_rule(self):
        for name in ('"Sp Ec"', "mIx::group", '"COUNT"', '"003"'):
            for sep in (" ", "\n"):
                rhs = sep.join(("DFM", "REDUNDANT", "VIAS", "COUNT", name, ">=", "0", "<", "Limit", "RDB", "${Out}/Sub.Rdb"))
                x, after, rule = self.checked("X = "+rhs+"\nRDB = A\nRDB:Rule { COPY A }")
                op = x.expression
                self.assertEqual((op.op, op.source_text, op.operands[0].value, op.operands[0].source_text),
                                 (COUNT, rhs, name.strip('"'), name))
                self.assertEqual([(c.op,c.value.source_text) for c in op.constraints], [(">=","0"),("<","Limit")])
                f, = op.modifiers
                self.assertEqual((f.kind, f.source_text, f.arguments[0].value),
                                 ("RDB", "RDB"+sep+"${Out}/Sub.Rdb", "${Out}/Sub.Rdb"))
                self.assertEqual((after.name, rule.name), ("RDB", "RDB:RULE"))
        x, rdb = self.checked('X = DFM REDUNDANT VIAS COUNT "S" <= 1\nDFM RDB X "Other"')
        self.assertEqual((x.expression.modifiers,rdb.op), ([], "DFM RDB"))
        rule, = self.checked('R {\nDFM REDUNDANT VIAS COUNT "S" == 0\nRDB AND Other\n}')
        self.assertEqual([n.op for n in rule.body], [COUNT, "AND"])

    def test_both_selectors_distinguish_layer_spec_and_quantification(self):
        for positive in (BASE, NEG):
            for sep in (" ", "\n"):
                rhs = sep.join((*positive.lower().split(), "(A OR V)", '"Mi x"', "flat", "quantify",
                                "rgid", "rgfs", "rgls", "prgid", "prgfs"))
                x, after = self.checked("X = "+rhs+"\nFLAT = A")
                op = x.expression
                primary, spec = op.operands
                self.assertEqual((op.op,primary.op,spec.value,op.source_text,after.name),
                                 (positive,"OR","Mi x",rhs,"FLAT"))
                mode, quantify = op.modifiers
                self.assertEqual((mode.kind,quantify.kind),("FLAT","QUANTIFY"))
                self.assertEqual([(f.kind,f.source_text) for f in quantify.arguments],
                                 [(w.upper(), w) for w in ("rgid","rgfs","rgls","prgid","prgfs")])
        op = self.checked("X = DFM REDUNDANT VIAS COUNT::Input SpecName")[0].expression
        self.assertEqual((op.op,op.operands[0].name,op.operands[1].value), (BASE,"COUNT::INPUT","SpecName"))
        self.assertFalse(self.issues(LAYERS+VRA+"X = "+NEG+" V mIx hierarchical quantify"))

    def test_interval_domain_and_source_ranges(self):
        for bounds in ("< 1", "> 0", ">= 0", "<= 0", "== 0", "!= 2", "< 5 >= 1", "> 1 <= 3", ">= 2 <= 2"):
            src = SPEC+"X = "+COUNT+" Mix "+bounds
            self.checked(src)
            self.assertFalse(self.issues(src))
        cases = (("< 0","count","0"), ("== -1","count","-1"), ("> 1.5","count","1.5"),
                 (">= (1 / 2)","count","(1 / 2)"), ("< 3 <= 5","interval","<= 5"),
                 ("!= 1 < 3","interval","< 3"), (">= 9 < 3","interval","< 3"),
                 ("<= 2 > 2","interval","> 2"), (">= 1 < 4 < 6","interval","< 6"),
                 ('== 2 RDB "One" RDB Two',"option","RDB Two"))
        for tail,code,site in cases:
            with self.subTest(tail=tail):
                src = SPEC+"X = "+COUNT+" Mix "+tail
                e, = self.issues(src)
                self.assertEqual((e.code,src[e.start_offset:e.end_offset]),("semantic.via."+code,site))

    def test_known_variable_bounds_and_unknown_configurations(self):
        direct = 'VARIABLE "Grid size" (3 / 2)\n'
        bound = 'X = '+COUNT+' Mix >= ("Grid size" * 3)'
        for before,src,expected in ((direct,bound,["semantic.via.count"]),
            ('VARIABLE "Grid size" ENVIRONMENT\n',bound,[]),
            ("#IFDEF F\nVARIABLE N -1\n#ELSE\nVARIABLE N 2\n#ENDIF\n","X = "+COUNT+" Mix == N",[]),
            ("#IFDEF F\nVARIABLE N -1\n#ELSE\nVARIABLE N (1 - 2)\n#ENDIF\n","X = "+COUNT+" Mix == N",["semantic.via.count"]),
            ("#IFDEF F\nVARIABLE N -1\n#ENDIF\n","#IFDEF F\nX = "+COUNT+" Mix == N\n#ENDIF",["semantic.via.count"])):
            with self.subTest(before=before):
                self.assertEqual([d.code for d in self.issues(SPEC+before+src)],expected)

    def test_specification_namespace_order_and_macro_scope(self):
        for src, code in ((SPEC+USE,None), (USE+SPEC,"spec_order"), (VRA+USE,"unknown_spec"),
                          (LAYERS+"LAYER Mix 4\n"+USE,"unknown_spec"),
                          (LAYERS+SPEC+"X = "+BASE+" V Mix FLAT","unknown_spec"),
                          (LAYERS+"X = "+BASE+" V Mix FLAT\n"+VRA,None),
                          ("DMACRO Owner {\n"+SPEC+"}\n"+USE,"unknown_spec"),
                          ("DMACRO Check {\n"+USE+"}\n"+SPEC,None),
                          ("DMACRO Check Name {\nX = "+COUNT+" Name < 1\n}",None)):
            with self.subTest(code=code,src=src[:15]):
                ds = self.issues(src)
                self.assertEqual([d.code for d in ds], [] if code is None else ["semantic.via."+code])
                if ds:
                    self.assertEqual(src[ds[0].start_offset:ds[0].end_offset].strip('"').upper(),"MIX")
        e, = self.issues(SPEC+"X = COPY Mix")
        self.assertEqual(e.code,"semantic.reference.undefined")

    def test_spec_reference_uses_reachable_prior_branches(self):
        first = "#IFDEF Flag\n"+SPEC+"#ENDIF\n"
        if_defined = "#IFDEF Flag\n"+USE+"#ENDIF\n"
        if_undefined = "#IFNDEF Flag\n"+USE+"#ENDIF\n"
        cases = (
            ("unconditional use", first+USE, "conditional_spec"),
            ("same guard", first+if_defined, None),
            ("opposite guard", first+if_undefined, "unknown_spec"),
            # A later assignment determines reachability of the use, not the earlier spec.
            ("undefine then ifdef", first+"#UNDEFINE Flag\n"+if_defined, None),
            ("undefine then ifndef", first+"#UNDEFINE Flag\n"+if_undefined, "conditional_spec"),
            ("define then ifdef", first+"#DEFINE Flag\n"+if_defined, "conditional_spec"),
            ("define then ifndef", first+"#DEFINE Flag\n"+if_undefined, None),
            ("both branches", "#IFDEF Flag\n"+SPEC+"#ELSE\n"+SPEC+"#ENDIF\n"+USE, None),
            ("later spec", if_defined+SPEC, "spec_order"),
        )
        for case,src,code in cases:
            for strict in (False,True):
                with self.subTest(case=case,strict=strict):
                    self.assertEqual([(d.code,d.severity) for d in self.issues(src,strict)],
                                     [] if not code else [("semantic.via."+code,"error" if strict or code=="spec_order" else "warning")])

    def test_malformed_fields_leave_the_following_definition_intact(self):
        for rhs in (BASE, NEG+" V", COUNT, COUNT+' "S"', COUNT+" Mix RDB Out",
                    COUNT+" Mix >", COUNT+" Mix > 1 RDB", NEG+" V Spec RGID"):
            with self.subTest(rhs=rhs):
                src = "X = "+rhs+"\nAFTER = A"
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                tree,ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name,"AFTER")
        for flags,bad in (("HIERARCHICAL FLAT","FLAT"),("QUANTIFY RGFS RGFS","RGFS"),("QUANTIFY QUANTIFY","QUANTIFY")):
            src=LAYERS+VRA+"X = "+BASE+" V Mix "+flags
            e,=self.issues(src)
            self.assertEqual((e.code,e.start_offset),("semantic.via.option",src.rfind(bad)))

    def test_spec_order_across_include_origins(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"defs").write_text(SPEC); (root/"uses").write_text(USE)
            for first,second,codes in (("defs","uses",[]),("uses","defs",["semantic.via.spec_order"])):
                deck=root/"deck"; deck.write_text(f'INCLUDE "{first}"\nINCLUDE "{second}"\n')
                ds=validate_svrf_file(deck,strict=True,run_directory=root).errors
                self.assertEqual([d.code for d in ds],codes)
                if ds:
                    self.assertEqual((Path(ds[0].filename).name,ds[0].line),("uses",1))
