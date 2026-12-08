"""SIZE grammar, static constraints, and source ownership in both operand orders."""
import itertools
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import LAYER_EXPRESSION, SCALAR_EXPRESSION, annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter


DECL = "LAYER W 1\nLAYER R 2\nLAYER Q 3\nVARIABLE D 4\nVARIABLE P 1\n"


class SizingTests(unittest.TestCase):
    def read(self, source):
        t = parse(source, strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        return t

    def test_restriction_roles_and_spans(self):
        for form, kind, sep, step in itertools.product(("SIZE W","W SIZE"), ("INSIDE","OUTSIDE"), (" ","\n"), ("","STEP (P + 1)")):
            with self.subTest(form=form,kind=kind,step=step,sep=sep):
                words = [*form.split(),"BY","D",kind,"OF","R"]
                if step:
                    words.extend(("STEP","(P + 1)"))
                src = DECL+"Out = "+sep.join(words)+"\nNext { COPY W }"
                t = self.read(src)
                op = t.statements[-2].expression
                self.assertEqual((op.op, [v.name for v in op.operands]), ("SIZE",["W"]))
                by, limit = op.modifiers
                self.assertEqual((by[0],by[1].name,by[1].source_text), ("BY","D","D"))
                self.assertIsInstance(limit,ast.SizeRestriction)
                self.assertEqual((limit.kind,limit.layer.source_text,limit.step.source_text if step else limit.step),
                                 (kind+" OF","R","(P + 1)" if step else None))
                self.assertEqual(src[limit.start_offset:limit.end_offset],sep.join(words[words.index(kind):]))
                roles = annotate_expression_contexts(t)
                self.assertIn(LAYER_EXPRESSION,roles.get(limit.layer))
                if step:
                    self.assertIn(SCALAR_EXPRESSION,roles.get(limit.step.left))
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)

    def test_available_modes_qualifiers_and_bounds(self):
        for tail in ("-2", "0", "2 OVERLAP ONLY", "2 OVERUNDER BY POLYGON", "3 UNDEROVER",
                     "2 INSIDE OF R BEVEL 17 ALLOW 45", "1 OUTSIDE OF R STEP (2+4) TRUNCATE 0",
                     "0 TRUNCATE 0 MAXANGLE 90", "(-4) TRUNCATE D MAXANGLE (90+45) BY POLYGON",
                     "2 TRUNCATE 1 BEVEL (2*2) ALLOW 45", "P BEVEL 1", "D BY POLYGON"):
            src = DECL+"Out = SIZE W BY "+tail
            with self.subTest(tail=tail):
                self.read(src)
                self.assertFalse(validate_svrf(src,strict=True,follow_includes=False).diagnostics)
        src = DECL+"Out = W SIZE BY P TRUNCATE (D - 1) MAXANGLE 120 BY POLYGON"
        mods = self.read(src).statements[-1].expression.modifiers[1:]
        self.assertEqual([(m.kind,m.source_text) for m in mods],
                         [("TRUNCATE","TRUNCATE (D - 1)"),("MAXANGLE","MAXANGLE 120"),("BY POLYGON","BY POLYGON")])

    def test_validation_at_the_offending_field(self):
        invalid = [("0 "+mode, "distance", "0") for mode in
                   ("OVERLAP ONLY","OVERUNDER","UNDEROVER","BEVEL 2","INSIDE OF R","OUTSIDE OF R")]
        invalid += [("1 "+mode+" R STEP (1-1)","step","(1-1)") for mode in ("INSIDE OF","OUTSIDE OF")]
        invalid += [("2 TRUNCATE -1","truncate","-1"),("2 TRUNCATE 1 MAXANGLE 89","maxangle","89"),
                    ("2 TRUNCATE 1 MAXANGLE 136","maxangle","136"),("2 BEVEL 2.5","bevel","2.5"),
                    ("2 BEVEL 0","bevel","0"),("2 TRUNCATE 0 MAXANGLE 90 BEVEL 2","bevel_conflict","BEVEL 2")]
        invalid += [("2 "+mode+" BEVEL 2","bevel_conflict","BEVEL 2") for mode in ("OVERLAP ONLY","OVERUNDER","UNDEROVER")]
        invalid += [("2 "+mode+" BY POLYGON","polygon_conflict","BY POLYGON") for mode in ("OVERLAP ONLY","INSIDE OF R","OUTSIDE OF R")]
        for tail, code, site in invalid:
            src = DECL+"Out = SIZE W BY "+tail
            with self.subTest(tail=tail):
                self.read(src)
                for strict in (False, True):
                    d, = validate_svrf(src,strict=strict,follow_includes=False).diagnostics
                    self.assertEqual((d.code,d.severity,src[d.start_offset:d.end_offset]),("semantic.size."+code,"error",site))

    def test_references_and_connectivity_dependencies(self):
        for kind in ("INSIDE OF","OUTSIDE OF"):
            src = DECL+"Out = SIZE W BY Distance "+kind+' "Missing Shape" STEP MissingStep TRUNCATE MissingCut'
            for strict in (False,True):
                ds = validate_svrf(src,strict=strict,follow_includes=False).diagnostics
                self.assertEqual({(d.code,src[d.start_offset:d.end_offset]) for d in ds},
                                 {("semantic.reference.undefined",'"Missing Shape"'),
                                  *(("semantic.reference.scalar_undefined", n) for n in ("Distance","MissingStep","MissingCut"))})
                self.assertEqual({d.severity for d in ds},{"error" if strict else "warning"})
            for layer,step,dependent in (("Bad","P",True),("R","Bad",False)):
                src = DECL+"Bad = NET W vss\nOut = SIZE W BY 1 "+kind+" "+layer+" STEP "+step+"\nCONNECT Out"
                issues = [d for d in validate_svrf(src,strict=True,follow_includes=False).diagnostics
                          if d.code=="semantic.connect.dependent_layer"]
                self.assertEqual([src[d.start_offset:d.end_offset] for d in issues],["Out"] if dependent else [])

    def test_statement_ownership_and_ast_driven_formatting(self):
        cases = [("SIZE W BY 1 OR R","OR"),("SIZE W BY 1 INSIDE Q","INSIDE"),
                 ("MAGNIFY SIZE W BY 1 BY 2","MAGNIFY"),("OR SIZE W BY 1 Q","OR"),
                 ("SIZE SIZE W BY D UNDEROVER BY 2 OVERUNDER","SIZE"),
                 ("(Q OR W) SIZE BY 2 INSIDE OF (W OR R) STEP P","SIZE")]
        for expr,head in cases:
            src = DECL+"Out = "+expr+"\nNext { COPY R }"
            t = self.read(src)
            self.assertEqual((t.statements[-2].expression.op,t.statements[-1].name),(head,"NEXT"))
        src = "Check {\nSIZE W BY 2 INSIDE OF R\nSTEP::Name = COPY W\nCOPY W\n}"
        size, assignment, following = self.read(src).statements[0].body
        r = size.modifiers[-1]
        self.assertEqual((r.step,assignment.name,following.op),(None,"STEP::NAME","COPY"))
        r.kind, r.layer, r.step = "OUTSIDE OF", ast.LayerRef("Q"), ast.NumberLiteral(4)
        self.assertEqual(SvrfPrinter().emit(size),"SIZE W BY 2 OUTSIDE OF Q STEP 4")

    def test_reordered_fields_do_not_steal_a_parent_or_previous_check(self):
        for expr in ("SIZE BY D W OVERUNDER", "SIZE W OVERUNDER BY D", "SIZE BY D OVERUNDER W",
                     "SIZE OVERUNDER W BY D", "SIZE\nBY\nD\nW\nOVERUNDER", "W SIZE OVERUNDER BY D"):
            src = DECL+"Out = "+expr
            op = self.read(src).statements[-1].expression
            self.assertEqual((op.operands[0].name,op.modifiers[0][1].name,op.modifiers[1]),("W","D","OVERUNDER"))
        for leading in ("COPY W","W","Tmp = COPY W"):
            src = DECL+"Check {\n"+leading+"\nSIZE BY D (W OR R) OVERUNDER\n}"
            a,b = self.read(src).statements[-1].body
            self.assertEqual((a.source_text,b.op,b.operands[0].op),(leading,"SIZE","OR"))
        src = DECL+"Check {\nCOPY W\nSIZE BY (D + 1) R OVERUNDER\n}"
        a,b = self.read(src).statements[-1].body
        self.assertEqual((a.op,b.op,b.operands[0].name),("COPY","SIZE","R"))

    def test_malformed_fields_keep_following_rule(self):
        tails = ("SIZE", "SIZE BY 1", "SIZE W 1", "SIZE W BY", 'SIZE W BY "bad"', "W SIZE BY",
                 "SIZE W BY 1 OVERLAP", "SIZE W BY 1 INSIDE OF", "SIZE W BY 1 INSIDE OF R STEP",
                 "SIZE W BY 1 STEP 2", "SIZE W BY 1 OVERUNDER UNDEROVER", "SIZE W BY 1 BY 2",
                 "W SIZE BY 1 BY 2","SIZE W BY 1 MAXANGLE 90", "SIZE W BY 1 ALLOW 45",
                 "SIZE W BY 1 BEVEL 2 ALLOW 40", "SIZE W BY 1 TRUNCATE 0 TRUNCATE 2")
        for expr in tails:
            src = "Check {\n"+expr+"\nCOPY R\n}\nNext { COPY Q }"
            with self.subTest(expr=expr):
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                check,following = parse(src).statements
                error,keep = check.body
                self.assertIsInstance(error,ast.ErrorNode)
                self.assertEqual((error.source_text,keep.op,following.start_offset),(expr,"COPY",src.index("Next")))
