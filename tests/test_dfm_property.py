import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class PropertyTests(unittest.TestCase):
    prefix = "LAYER A 1\nLAYER B 2\nLAYER C 3\nE = ANGLE A == 0\nERR = OFFGRID A 2\nVARIABLE hi 2\n"

    def check(self, body, expected=()):
        src = self.prefix+"Output = DFM PROPERTY "+body+"\nTail { COPY A }"
        tree = parse(src,strict=True)
        self.assertEqual(tree.statements[-1].name,"TAIL")
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree),strict=True)))
        ds = validate_svrf(src,strict=True,follow_includes=False).diagnostics
        self.assertCountEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds],expected)
        return tree.statements[-2].expression

    def test_definition_and_interval_own_their_sources(self):
        for sep in (" ", "\n", "\r\n"):
            label, value = "+MiX", "(COUNT(B) > 1 ? AREA(A) : PERIM(B))"
            definition = f"[{label} = {value}]{sep}! >= 0{sep}< hi ABSOLUTE .25"
            op = self.check(sep.join(("A","B","OVERLAP","ABUT ALSO","MULTI","SPLIT ALL",
                                      "ACCUMULATE ONLY","BY NET NOHIER",definition,"[-=PROPERTY_REF(+MiX)]")))
            self.assertEqual([a.name for a in op.operands],["A","B"])
            self.assertEqual([f.kind for f in op.modifiers[:-2]],
                             ["OVERLAP","ABUT ALSO","MULTI","SPLIT","ACCUMULATE","BY NET"])
            self.assertEqual([f.arguments[0].kind for f in op.modifiers[3:6]],["ALL","ONLY","NOHIER"])
            f,g = op.modifiers[-2:]
            self.assertEqual((f.source_text,f.name.source_text,f.expression.source_text),(definition,label,value))
            self.assertEqual((f.expression.op,f.negated,f.absolute,f.tolerance.value),("?:",True,True,.25))
            self.assertEqual([(c.op,c.source_text) for c in f.constraints],[(">=",">= 0"),("<","< hi")])
            self.assertEqual((g.name.value,g.expression.args[0].value),("-",label))

    def test_clustering_and_ownership(self):
        for field,site in (("NODAL CONNECTED","CONNECTED"),("OVERLAP NODAL","NODAL"),("MULTI","MULTI"),
                           ("OVERLAP SINGULAR","SINGULAR"),("OVERLAP EXACT REGION","REGION"),
                           ("OVERLAP REGION FULLMATCH","FULLMATCH"),("OVERLAP NOMULTI MULTI","MULTI"),
                           ("NOHIER","NOHIER"),("CORNER","CORNER"),("DBU DBU","DBU"),
                           ("PRESERVE BY CELL ONLY","PRESERVE"),("ACCUMULATE ONLY BY NET ONLY","ACCUMULATE ONLY")):
            self.check("A B "+field,[("semantic.property.option",site)])
        self.check("A B NODAL MULTI NOPUSH ACCUMULATE ONLY BY NET NOHIER BY CELL")
        self.check("A B OVERLAP ABUT ALSO SINGULAR EXACT FULLMATCH CONNECTED BY NET ONLY NOHIER")
        op=self.check("A INSIDE OF (-1) 0 1 2 INSIDE OF 1 2 3 4 BY CELL ONLY NOHIER")
        self.assertEqual([len(f.arguments) for f in op.modifiers],[4,4,2])
        self.check("A CONNECTED",[("semantic.property.option","CONNECTED")])
        self.check("E B",[("semantic.property.layer_kind","E")])
        self.check("A E OVERLAP EXACT",[("semantic.property.layer_kind","E")])
        self.check("ERR A NODAL",[("semantic.property.layer_kind","ERR")])
        self.check("A SPLIT PRIMARY",[("semantic.property.layer_kind","A")])
        self.check("ERR B OVERLAP SPLIT PRIMARY")
        self.check("A [p=1] < hi > 3",[("semantic.property.interval","> 3")])

    def test_exact_property_names_and_function_roles(self):
        for access in ("PROPERTY","SPROPERTY","PSPROPERTY","NETPROPERTY","VPROPERTY","NETVPROPERTY","SVPROPERTY"):
            for name in ("+Tmp","mixed.Name","Case-id",'"1 space"',"42"):
                op=self.check(f"A B [{name}={access}(B,{name})] [{name}=1] [-={access}_REF({name})]")
                f,g,h=op.modifiers
                self.assertEqual([f.name.value,g.name.value,h.expression.args[0].value,f.expression.args[1].value],
                                 [name.strip('"')]*4)
        for name in ("PERIM","PERIMX","PERIMETERY","GLOBALNETID","NETID","PSNETID","NARAC","ORDINAL"):
            self.check(f"A B [r={name}(B)]")
            self.check(f"A B [r={name}(C)]",[("semantic.property.input","C")])
        self.check("A B [r=NIPROPERTY(B,MiX,NETID(A))]",[("semantic.property.net_index","B")])
        self.check("A B [r=NIPROPERTY(A,MiX,NETID(B))]",[("semantic.property.input","A")])
        self.check("A B NODAL [r=LENGTH(B:EDGE)]",[("semantic.property.derivation","B:EDGE")])
        self.check("A [p=1] [q=SPROPERTY_REF(P)]",[("semantic.property.reference","P")])
        self.check("A [-=1] [q=PROPERTY_REF(-)]",[("semantic.property.reference","-")])
        self.check("A [q=PROPERTY_REF(p)] [p=1]",[("semantic.property.reference","p")])
        self.check("A [q=PROPERTY(A)]",[("semantic.property.arity","PROPERTY(A)")])
        self.check("A [q=PROPERTY_REF()]",[("semantic.property.arity","PROPERTY_REF()")])

    def test_real_statement_boundaries_and_quoted_arguments(self):
        op=self.check('A (B OR C) OVERLAP [label=PROPERTY("A", "MiX")]')
        self.assertEqual([type(x) for x in op.operands],[ast.LayerRef,ast.BinaryOp])
        text="CMACRO worker Mixed.Name other \"Case Name\" 2\n"
        call,=parse(text,strict=True).statements
        self.assertEqual([type(x) for x in call.arguments],[ast.LayerRef,ast.LayerRef,ast.StringLiteral,ast.NumberLiteral])
        self.assertEqual([x.source_text for x in call.arguments],["Mixed.Name","other",'"Case Name"',"2"])

    def test_malformed_fields_and_recovery(self):
        for bad in ("BY", "BY LAYER", "ABUT [p=1]", "INSIDE OF -1 0 1 2", "ACCUMULATE BY CELL",
                    "[=2]", "[p=]", "[p=1] !", "[p=1] ABSOLUTE", "[p=AREA(A,)]"):
            with self.subTest(bad=bad):
                src="Output = DFM PROPERTY A "+bad+"\nTail { COPY A }"
                with self.assertRaises(ParseError):
                    parse(src,strict=True)
                tree,ds=parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name,"TAIL")
