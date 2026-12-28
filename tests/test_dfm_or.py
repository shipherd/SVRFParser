from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


class DfmOrSyntax(CrossParserChecks):
    def test_methods_modes_and_spans(self):
        for method in ("sum", "minimum", "maximum", "average", "represent", "vector"):
            for sep in (" ", "\n"):
                with self.subTest(method=method, sep=sep):
                    text = sep.join(("dfm", "or", "(COPY Base)", "Extra", method, "edge", "conflicts", "strict"))
                    tree, _ = self.trees("Joined = " + text + "\nAfter = Joined")
                    joined, after = tree.statements
                    op = joined.expression
                    self.assertIsInstance(op, ast.DRCOp)
                    self.assertEqual((op.op, op.source_text, op.constraints, after.name),
                                     ("DFM OR", text, [], "AFTER"))
                    self.assertEqual([x.source_text for x in op.operands], ["(COPY Base)", "Extra"])
                    self.assertTrue(all(isinstance(f, ast.GeometryOption) for f in op.modifiers))
                    self.assertEqual([f.kind for f in op.modifiers], [method.upper(), "EDGE", "STRICT"])
                    edge = op.modifiers[1]
                    self.assertEqual(edge.source_text, "edge" + sep + "conflicts")
                    child, = edge.arguments
                    self.assertEqual((child.kind, child.source_text, child.arguments), ("CONFLICTS", "conflicts", []))

    def test_prefix_target_and_trailing_policy(self):
        tree, _ = self.trees('X=DFM\nOR\nonto\n"First"\n(One OR Two)\n3\nvector\nfullmatch\nstrict\n'
                             'Y=DFM OR X Third EDGE BOTH average\nZ=DFM OR X')
        x, y, z = (s.expression for s in tree.statements)
        self.assertEqual([a.source_text for a in x.operands], ['"First"', "(One OR Two)", "3"])
        self.assertEqual([m.kind for m in x.modifiers], ["ONTO", "VECTOR", "FULLMATCH", "STRICT"])
        self.assertEqual(x.modifiers[0].source_text, "onto")
        self.assertEqual([m.kind for m in y.modifiers], ["EDGE", "AVERAGE"])
        self.assertEqual(y.modifiers[0].arguments[0].kind, "BOTH")
        self.assertEqual((len(z.operands), z.modifiers), (1, []))

    def test_qualified_names_and_statement_boundaries(self):
        tree, _ = self.trees("CheckA {\nX=DFM OR Edge::Data\nonto::Extra\nsum::Last\nVECTOR\n"
                             "STRICT=One\nDFM OR One\nTwo AND Three\nCOPY Four\n}")
        x, named, join, boolean, copy = tree.statements[0].body
        self.assertEqual([a.name for a in x.expression.operands], ["EDGE::DATA", "ONTO::EXTRA", "SUM::LAST"])
        self.assertEqual((x.expression.modifiers[0].kind, named.name, len(join.operands), boolean.op, copy.op),
                         ("VECTOR", "STRICT", 1, "AND", "COPY"))

    def test_distinct_heads_and_outer_boolean(self):
        tree, _ = self.trees("X=One OR Two\nY=DFM OR EDGE One Two\n"
                             "Z=(DFM OR One Two MAXIMUM) AND Three")
        ordinary, longer, outer = (s.expression for s in tree.statements)
        self.assertIsInstance(ordinary, ast.BinaryOp)
        self.assertEqual((ordinary.op, longer.op, outer.op, outer.left.op), ("OR", "DFM OR EDGE", "AND", "DFM OR"))

    def test_grouped_inputs_do_not_become_modifiers(self):
        tree, _ = self.trees("X=DFM OR (EDGE) (sum) (ONTO) (CLUSTER) VECTOR\nY=DFM OR X (-1) STRICT")
        first, second = (s.expression for s in tree.statements)
        self.assertEqual([x.name for x in first.operands], ["EDGE", "SUM", "ONTO", "CLUSTER"])
        self.assertEqual([x.kind for x in first.modifiers], ["VECTOR"])
        self.assertEqual(second.operands[-1].value, -1)

    def test_bad_syntax_does_not_consume_next_definition(self):
        for rhs, site in (("", "After"), ("ONTO", "After"), ("SUM", "SUM"), ("ONTO ONTO A B", "ONTO"),
                          ("A ONTO B", "ONTO"), ("A BOTH", "BOTH"), ("A CONFLICTS", "CONFLICTS"),
                          ("A EDGE STRICT BOTH", "BOTH"), ("A SUM B", "B"), ("A VECTOR 9", "9"),
                          ("A >= 1", ">="), ("A EDGE < 2", "<"), ("A [invalid=2]", "[")):
            with self.subTest(rhs=rhs):
                src = "X=DFM OR " + rhs + "\nAfter=2"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertTrue(errors)
                self.assertEqual(tree.statements[-1].name, "AFTER")
                self.check(src, "validation.parse_error", site)


class DfmOrValidation(CrossParserChecks):
    base = ("LAYER MetalA 1\nPolyA=SIZE MetalA BY 1\nSideA=DFM DIRECTION MetalA UP\n"
            "FaultA=DRAWN ACUTE\nFaultB=EXTERNAL MetalA < 2\n")
    kind = "semantic.dfm_or.layer_kind"

    def test_mutually_exclusive_and_dependent_options(self):
        for rhs, code, site in (
                ("ONTO MetalA", "layers", "ONTO"), ("MetalA SUM AVERAGE", "merge", "AVERAGE"),
                ("MetalA VECTOR REPRESENT", "merge", "REPRESENT"), ("MetalA SUM SUM", "duplicate", "SUM"),
                ("MetalA STRICT STRICT", "duplicate", "STRICT"), ("MetalA EDGE EDGE", "duplicate", "EDGE"),
                ("MetalA EDGE BOTH CONFLICTS", "edge", "CONFLICTS"), ("MetalA EDGE BOTH BOTH", "edge", "BOTH"),
                ("MetalA EDGE CLUSTER", "mode", "CLUSTER"), ("FaultA CLUSTER EDGE BOTH", "mode", "EDGE BOTH"),
                ("ONTO MetalA PolyA EDGE", "mode", "EDGE"), ("ONTO FaultA FaultB CLUSTER", "mode", "CLUSTER"),
                ("FaultA CLUSTER FULLMATCH FULLMATCH", "duplicate", "FULLMATCH"),
                ("MetalA FULLMATCH", "fullmatch", "FULLMATCH"), ("SideA EDGE FULLMATCH", "fullmatch", "FULLMATCH")):
            with self.subTest(rhs=rhs):
                src = self.base + "Joined=DFM OR " + rhs
                self.trees(src)
                self.check(src, "semantic.dfm_or." + code, site)

    def test_input_kinds_and_numbers(self):
        for rhs in ("MetalA", "PolyA VECTOR", "0 MetalA 1048575", "FaultA CLUSTER",
                    "FaultA FaultB FULLMATCH CLUSTER STRICT", "MetalA SideA FaultA EDGE BOTH",
                    "ONTO MetalA FaultA SideA FULLMATCH", "ONTO FaultA PolyA FULLMATCH"):
            with self.subTest(rhs=rhs):
                self.check(self.base + "X=DFM OR " + rhs)
        for rhs, site in (("MetalA SideA", "SideA"), ("FaultA", "FaultA"), ("SideA CLUSTER", "SideA"),
                          ("FaultA MetalA CLUSTER", "MetalA"), ("PolyA CLUSTER", "PolyA"),
                          ("0.125 EDGE", "0.125"), ("ONTO 2 1048576", "1048576"),
                          ("BadNumber VECTOR", "BadNumber"), ("(0 - 1)", "(0 - 1)")):
            with self.subTest(rhs=rhs):
                self.check(self.base + "VARIABLE BadNumber .25\nX=DFM OR " + rhs + "\nUse=COPY X", self.kind, site)
        self.check(self.base + "X=DFM OR MetalA Missing VECTOR", "semantic.reference.undefined", "Missing")

    def test_result_kinds_direct_and_through_aliases(self):
        for rhs, good, bad in (("MetalA PolyA", "SELECT POLYGONS", "EDGE"),
                               ("FaultA PolyA EDGE BOTH", "CLUSTER", "EDGE"),
                               ("FaultA FaultB CLUSTER FULLMATCH", "EDGE", "CLUSTER"),
                               ("ONTO MetalA SideA FaultA", "SELECT POLYGONS", "EDGE"),
                               ("ONTO SideA FaultA PolyA", "CLUSTER", "EDGE"),
                               ("ONTO FaultA SideA FULLMATCH", "EDGE", "CLUSTER")):
            expr = "DFM OR " + rhs
            for site in ("AliasA", "(" + expr + ")"):
                with self.subTest(rhs=rhs, site=site):
                    src = self.base + "ResultA=" + expr + "\nAliasA=ResultA\nProbe=DFM COPY " + site + " "
                    self.check(src + good)
                    self.check(src + bad, "semantic.dfm_copy.layer_kind", site)

    def test_property_sources_and_scopes(self):
        src = (self.base + "WithTag=DFM PROPERTY SideA [tagA=1]\nOther=WithTag\n"
               "ErrorsA=DFM PROPERTY FaultA [tagA=2]\n")
        self.check(src + 'X=DFM OR "Other" SUM', self.kind, '"Other"')
        self.check(src + "X=DFM OR ErrorsA CLUSTER FULLMATCH")
        self.check(src + "X=DFM OR ONTO Other ErrorsA\nUse=SIZE X BY 2", "semantic.size.layer_kind", "X")
        self.check(src + "X=DFM OR (DFM PROPERTY FaultA [p=3])", self.kind, "(DFM PROPERTY FaultA [p=3])")
        self.check(src + "DMACRO Local Other { X=DFM OR Other }")
        alt = src + "#IFDEF Switch\nSrcA=ErrorsA\n#ELSE\nSrcA=Other\n#ENDIF\n"
        self.check(alt + "X=DFM OR SrcA CLUSTER")
        self.check(alt + "#IFNDEF Switch\nX=DFM OR SrcA CLUSTER\n#ENDIF", self.kind, "SrcA")

    def test_strict_compares_persistent_properties(self):
        src = (self.base + "GroupA=DFM PROPERTY MetalA [idA=1] [idB=2] [+temp=0]\n"
               "Other=GroupA\nGroupB=DFM PROPERTY PolyA ")
        for fields in ('[idA=1]', '[ida=1] [idB=1]', '[idA="label"] [idB=1]', '[idA=VECTOR(1)] [idB=2]'):
            with self.subTest(fields=fields):
                deck = src + fields + "\nX=DFM OR Other GroupB"
                self.check(deck)
                self.check(deck + " STRICT", "semantic.dfm_or.strict", "STRICT", strict=False, severity="warning")
                self.check(deck + " STRICT", "semantic.dfm_or.strict", "STRICT")
        self.check(src + "[idB=3] [idA=4] [-=1]\nX=DFM OR Other GroupB STRICT")
        self.check(src + "PRESERVE [idA=3]\nX=DFM OR GroupA GroupB STRICT")
