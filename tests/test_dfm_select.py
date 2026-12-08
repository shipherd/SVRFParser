import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


HEAD = "DFM PROPERTY SELECT SECONDARY"
LAYERS = "LAYER W 1\nLAYER Ref 2\nLAYER Extra 3\n"


class DfmSelectTests(unittest.TestCase):
    def test_property_scopes_and_case(self):
        source = (LAYERS + "Out = " + HEAD + " W Ref OVERLAP MULTI\n"
                  "[ +Tmp = COUNT(Ref) ] ! >= 1 <= 5 ABSOLUTE .2\n"
                  "SELECT Ref NOMULTI [ \"MiXeD name\" = PROPERTY(Ref, +tMp)\n+ PROPERTY_REF(+Tmp) ]")
        tree = parse(source, strict=True)
        op = tree.statements[-1].expression
        self.assertEqual([n.name for n in op.operands], ["W", "REF"])
        overlap, multi, cluster, select = op.modifiers
        self.assertEqual((overlap.kind, multi.kind), ("OVERLAP", "MULTI"))
        self.assertEqual((cluster.name.value, cluster.negated, cluster.absolute, cluster.tolerance.value),
                         ("+Tmp", True, True, .2))
        self.assertEqual([(c.op, c.value.value) for c in cluster.constraints], [(">=", 1), ("<=", 5)])
        self.assertEqual((select.target.name, select.nomulti), ("REF", True))
        prop, = select.properties
        self.assertEqual(prop.name.value, "MiXeD name")
        self.assertEqual((prop.expression.left.args[1].value, prop.expression.right.args[0].value), ("+tMp", "+Tmp"))
        self.assertEqual(select.source_text, source[source.index("SELECT Ref"):])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        self.assertFalse(validate_svrf(source, strict=True, follow_includes=False).diagnostics)

    def test_target_names_and_boundaries(self):
        for target, name, kind, typ in (('Box::Side:extent_edge', 'BOX::SIDE', 'EXTENT_EDGE', ast.LayerRef),
                                        ('"Box:EDGE":extent', 'Box:EDGE', 'EXTENT', ast.StringLiteral),
                                        ('"Box:EDGE"', 'Box:EDGE', None, ast.StringLiteral),
                                        ('Box::EDGE', 'BOX::EDGE', None, ast.LayerRef)):
            with self.subTest(target=target):
                src = "O = " + "\n".join(HEAD.split()) + " W Ref SELECT " + target + "\nNOMULTI::A { COPY W }"
                a, rule = parse(src, strict=True).statements
                select, = a.expression.modifiers
                base = select.target.layer if kind else select.target
                self.assertIsInstance(base, typ)
                self.assertEqual(base.value if typ is ast.StringLiteral else base.name, name)
                self.assertEqual(getattr(select.target, "kind", None), kind)
                self.assertFalse(select.nomulti)
                self.assertEqual(rule.name, "NOMULTI::A")
        for definition in ("SECONDARY { COPY W }", "SECONDARY::S { COPY W }", "SECONDARY = COPY W"):
            a, b = parse("O = DFM PROPERTY SELECT\n" + definition, strict=True).statements
            self.assertEqual(a.expression.op, "DFM PROPERTY")
            self.assertEqual(b.name, definition.split()[0])

    def test_nested_ternary_ranges(self):
        src = "Out = "+HEAD+" W SELECT W:EDGE [ Q = 8 ? 1 : 2 ? 3 : 4 ]"
        ternary = parse(src, strict=True).statements[0].expression.modifiers[0].properties[0].expression
        self.assertEqual((ternary.source_text, ternary.right.source_text), ("8 ? 1 : 2 ? 3 : 4", "? 1 : 2 ? 3 : 4"))
        self.assertEqual((ternary.right.right.source_text, ternary.right.right.right.source_text), ("2 ? 3 : 4", "? 3 : 4"))

    def test_invalid_choices_are_located(self):
        cases = [("W SELECT W", "derivation", "W"), ("W Ref SELECT Extra", "target", "Extra"),
                 ("W Ref PRESERVE SELECT W:EDGE", "option", "PRESERVE"),
                 ("W Ref CORNER SELECT Ref", "option", "CORNER"), ("W NODAL SELECT W:EDGE", "option", "NODAL"),
                 ("W Ref INTERSECTING EXACT SELECT Ref", "option", "EXACT"),
                 ("W Ref OVERLAP ABUT ALSO SINGULAR EXACT REGION SELECT Ref", "option", "REGION"),
                 ("W Ref OVERLAP REGION FULLMATCH SELECT Ref", "option", "FULLMATCH"),
                 ("W Ref OVERLAP SINGULAR SELECT Ref", "option", "SINGULAR"),
                 ("W Ref OVERLAP MULTI NOMULTI SELECT Ref", "option", "NOMULTI"),
                 ("W GLOBALXY GLOBALXY SELECT W:EDGE", "option", "GLOBALXY"),
                 ("W Ref SELECT Ref [ -bad = 1 ]", "property_name", "-bad"),
                 ("W Ref SELECT Ref [ - = 2 ] == 2 ABSOLUTE -0.5", "tolerance", "-0.5")]
        for tail, code, spelling in cases:
            with self.subTest(tail=tail):
                s = LAYERS + "O = " + HEAD + " " + tail
                diag, = validate_svrf(s, strict=True, follow_includes=False).diagnostics
                self.assertEqual((diag.code, s[diag.start_offset:diag.end_offset]), ("semantic.select."+code, spelling))
        s = LAYERS + "O = " + HEAD + " W Ref SELECT Ref [ q = LENGTH(UndefShape) * PROPERTY(Undef2, key) ]"
        ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, s[d.start_offset:d.end_offset]) for d in ds],
                         [("semantic.reference.undefined", "UndefShape"), ("semantic.reference.undefined", "Undef2")])

    def test_missing_required_fields(self):
        for tail in ("SELECT W", "W", "W SELECT", "W [ p = ] SELECT W:EDGE",
                     "W SELECT W:EDGE [ k = 3 ] ABSOLUTE", "W SELECT W:EDGE NOMULTI NOMULTI"):
            with self.subTest(tail=tail), self.assertRaises(ParseError):
                parse("O = "+HEAD+" "+tail, strict=True)

    def test_macro_derivation_at_definition_or_call(self):
        for target, bad in (("Border", False), ("Box:EXTENT_EDGE", True)):
            src = (LAYERS + "DMACRO Pick Box Border {\n Small = "+HEAD+" Box CORNER SELECT "
                   +target+" [ p = 8 + ECX("+target+") ]\n}\nCMACRO Pick W W:EXTENT_EDGE")
            ds = validate_svrf(src, strict=True, follow_includes=False).diagnostics
            self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds],
                             [("semantic.select.macro_derivation", target)] * (2 if bad else 0))
