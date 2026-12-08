"""Field ownership, numeric limits and recovery in table-based geometry."""
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class MeasurementTableTests(unittest.TestCase):
    defs = "LAYER W 2\nLAYER B 3\nVARIABLE Pitch 2\n"
    growth = 'DFM GROW W TARGETAREA "AreaKey" MINWIDTH Pitch SPACE .5 STEP ".25" ITERATIONS 3'
    table = ("DFM MEASURE [W] BY POLYGON MEASURE ALL SPACE < 1 WIDTH2 >= .5 OPPOSITE EXTENDED Pitch "
             "PROJECTING > 2 WIDTH < 3 SQUARE RDB ONLY MiXeD.rdb MAXIMUM ALL NOEMPTY WINDOW 8 4 "
             "STEP 2 1 INSIDE OF LAYER B")

    def read(self, src):
        tree = parse(src, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree

    def check(self, row, issues):
        s = self.defs + "R {\n" + row + "\n}"
        self.read(s)
        for strict in (False, True):
            ds = validate_svrf(s, strict=strict, follow_includes=False).diagnostics
            self.assertEqual([(d.code, d.severity, s[d.start_offset:d.end_offset]) for d in ds],
                             [(code, "error", site) for code, site in issues])

    def test_growth_roles_and_limits(self):
        tree = self.read("A = " + self.growth + " AND B")
        op = tree.statements[0].expression.left
        self.assertEqual(op.op, "DFM GROW")
        self.assertEqual([m.kind for m in op.modifiers], ["TARGETAREA","MINWIDTH","SPACE","STEP","ITERATIONS"])
        vals = [m.arguments[0] for m in op.modifiers]
        self.assertEqual([v.value if hasattr(v, "value") else v.name for v in vals], ["AreaKey","PITCH",.5,".25",3])
        self.assertIsInstance(vals[0], ast.StringLiteral)
        self.assertIsInstance(vals[3], ast.StringLiteral)
        for m in op.modifiers:
            self.assertEqual(m.source_text, ("A = "+self.growth)[m.start_offset:m.end_offset])
        self.check(self.growth, [])
        self.check(self.growth.replace('"AreaKey"', '""'), [("semantic.grow.property",'""')])
        for val, valid in (("0",False),("(-1)",False),("2.5",False),("(2 + 1)",True),("60",True),
                           ('"CountKey"',True),("Pitch",True)):
            with self.subTest(val=val):
                self.check(self.growth[:-1]+val, [] if valid else [("semantic.grow.iterations",val)])

    def test_rows_and_operation_output(self):
        data = self.read("A = "+self.table+" AND B").statements[0].expression
        self.assertEqual((data.op, data.right.name), ("AND","B"))
        op = data.left
        self.assertEqual(op.operands[0].items[0].name, "W")
        self.assertEqual([o.kind for o in op.modifiers], ["BY POLYGON","MEASURE ALL","SPACE","WIDTH","RDB ONLY"])
        space, width, report = op.modifiers[2:]
        self.assertEqual([getattr(m,"kind",None) or m.op for m in space.arguments],
                         ["<","WIDTH2","OPPOSITE EXTENDED","PROJECTING"])
        self.assertEqual([getattr(m,"kind",None) or m.op for m in width.arguments], ["<","SQUARE"])
        dest, *opts = report.arguments
        self.assertEqual((dest.value,dest.source_text), ("MiXeD.rdb","MiXeD.rdb"))
        self.assertEqual([m.kind for m in opts], ["MAXIMUM ALL","NOEMPTY","WINDOW","STEP","INSIDE OF LAYER"])
        self.assertEqual([v.value for v in opts[2].values], [8,4])
        self.assertEqual(opts[-1].arguments[0].name,"B")
        self.check(self.table, [])
        self.check("DFM MEASURE W REGION SPACE < 2 WIDTH1 > 1 RDB %_t_.rpt MAXIMUM 8 BY CELL NOPSEUDO", [])
        self.check("DFM MEASURE W WIDTH < 2 RDB file INSIDE OF -1 -2 10 11", [])
        self.check("DFM MEASURE W WIDTH < 2 RDB file INSIDE OF EXTENT", [])
        for value,valid in (("ALL",True),("Pitch",True),("(1 + 1)",True),("0",False),("(-1)",False),("2.5",False)):
            self.check("DFM MEASURE W WIDTH < 2 RDB f MAXIMUM "+value,
                       [] if valid else [("semantic.measure.maximum",value)])
        self.check("TDDRC [W] REGION SPACE < 1", [("semantic.measure.region","REGION")])
        self.check("DFM MEASURE W WIDTH < 2 RDB f STEP 2 BY CELL",
                   [("semantic.measure.window","STEP 2"),("semantic.measure.partition","BY CELL")])
        self.check("DFM MEASURE W WIDTH < 2 RDB f INSIDE OF LAYER B BY CELL NOPSEUDO",
                   [("semantic.measure.partition","BY CELL NOPSEUDO")])
        for level, valid in (("",True),("0",True),("4",True),("Pitch",True),("3.5",False),("(-1)",False),("5",False)):
            with self.subTest(level=level):
                self.check("TDDRC W SPACE < 2 EXCLUDE SHIELDED "+level, [] if valid else [("semantic.measure.shield",level)])

    def test_breaks_preserve_each_field_and_following_statement(self):
        for text in (self.growth, self.table, "TDDRC W SPACE < .5 EXCLUDE SHIELDED 3 WIDTH > 1"):
            base = self.read(text).statements[0]
            words = text.split()
            layouts = [" /* split */\n".join(words)]
            layouts.extend(" ".join(words[:i])+"\n"+" ".join(words[i:]) for i in range(1,len(words)))
            for layout in layouts:
                with self.subTest(layout=layout):
                    node, following = self.read("R {\n"+layout+"\nCOPY B\n}").statements[0].body
                    self.assertTrue(base.structurally_equal(node))
                    self.assertEqual(following.op, "COPY")
        for name in ("WIDTH", "SPACE", "RDB", "WINDOW", "REGION"):
            first, second = self.read("DFM MEASURE W WIDTH < 2\n"+name+"::Check { COPY W }").statements
            self.assertEqual((len(first.modifiers),second.name), (1,name+"::CHECK"))
        for word in ("GROW","MEASURE"):
            first, second = self.read("DFM\n"+word+" = COPY W").statements
            self.assertEqual((first.op,second.name), ("DFM",word))

    def test_missing_fields_recover_before_next_definition(self):
        for row in (self.growth.replace("MINWIDTH Pitch ", ""), self.growth.replace("SPACE .5", 'SPACE "key"'),
                    self.growth.replace("SPACE .5", 'SPACE ("text")'), 'TDDRC W WIDTH < ("limit")',
                    self.growth+" STEP 1", "DFM GROW W TARGETAREA", "DFM MEASURE W", "TDDRC W WIDTH",
                    "DFM MEASURE [W SPACE < 2", "DFM MEASURE W WIDTH < 1 WIDTH1 > 3",
                    "DFM MEASURE W SPACE < 1 WIDTH2","DFM MEASURE W SPACE < 1 WIDTH1 < 2 WIDTH1 < 3",
                    "DFM MEASURE W SPACE < 1 OPPOSITE SQUARE", "DFM MEASURE W WIDTH < 1 OPPOSITE EXTENDED",
                    "DFM MEASURE W SPACE < 1 PROJECTING","DFM MEASURE W SPACE < 1 BY POLYGON",
                    "TDDRC W SPACE < 1 RDB f","DFM MEASURE W SPACE < 1 EXCLUDE SHIELDED",
                    "DFM MEASURE W WIDTH < 2 RDB","DFM MEASURE W WIDTH < 2 RDB ONLY",
                    "DFM MEASURE W WIDTH < 2 RDB f MAXIMUM", "DFM MEASURE W WIDTH < 2 RDB f WINDOW",
                    "DFM MEASURE W WIDTH < 2 RDB f MAXIMUM ALL MAXIMUM 2", "DFM MEASURE W WIDTH < 1 RDB f NOPSEUDO",
                    "DFM MEASURE W WIDTH < 2 RDB f INSIDE OF 2 3", "DFM MEASURE W WIDTH < 2 RDB f WIDTH > 2"):
            with self.subTest(row=row):
                src = row + "\nNEXT { COPY W }"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                nodes = parse(src).statements
                self.assertIsInstance(nodes[0], ast.ErrorNode)
                self.assertEqual(nodes[-1].name, "NEXT")
