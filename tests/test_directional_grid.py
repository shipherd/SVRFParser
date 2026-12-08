import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class DirectionalGridTests(unittest.TestCase):
    prefix = "LAYER W 1\nLAYER Mask 2\n"
    op = "OFFGRID DIRECTIONAL W INSIDE OF LAYER Mask"

    def findings(self, text):
        return [(d.code, text[d.start_offset:d.end_offset]) for d in
                validate_svrf(text, strict=True, follow_includes=False).diagnostics]

    def tree(self, text):
        t = parse(text, strict=True)
        printed = SvrfPrinter().emit(t)
        self.assertTrue(t.structurally_equal(parse(printed, strict=True)))
        return t

    def choice(self, yes, no, rest, control="#IFDEF F"):
        return self.prefix + "Rule {\n" + control + "\n" + yes + "\n#ELSE\n" + no + "\n#ENDIF\n" + rest + "\n}"

    def test_shared_rows_and_assignment_remain_in_physical_scope(self):
        yes = 'X = OFFGRID DIRECTIONAL "W" INSIDE OF LAYER Mask EDGE'
        no = "Y = " + self.op
        for control in ("#IFDEF F", "#IFNDEF F", "#IFDEF_EXP F >= 2"):
            text = self.choice(yes, no, "LEFT (0.1 + 0.2) 0 FACE\nBOTTOM 2 1 NOFACE\nCOPY W", control)
            t = self.tree(text)
            choice, follow = t.statements[-1].body
            self.assertIsInstance(choice, ast.GridDirectionChoice)
            self.assertEqual((choice.directive, choice.then_body[0].name, choice.else_body[0].name, follow.op),
                             (control.split()[0], "X", "Y", "COPY"))
            self.assertEqual([r.kind for r in choice.rows], ["LEFT", "BOTTOM"])
            self.assertEqual([r.source_text for r in choice.rows[0].arguments], ["(0.1 + 0.2)", "0", "FACE"])
            self.assertEqual(choice.rows[1].source_text, "BOTTOM 2 1 NOFACE")
            self.assertEqual(choice.then_body[0].source_text, yes)
            self.assertEqual(SvrfPrinter().emit(t).count("BOTTOM"), 1)
            self.assertEqual(self.findings(text), [])

    def test_option_ownership_stops_before_an_independent_statement(self):
        src = self.prefix + "Rule {\n" + self.op + "\nLEFT 1 0\nRIGHT AND W\n}"
        self.assertEqual([x.op for x in self.tree(src).statements[-1].body], ["OFFGRID DIRECTIONAL", "AND"])
        text = self.choice(self.op+" LEFT 1 0", "COPY W", "TOP = COPY W\nCOPY TOP")
        cond, assign, follow = self.tree(text).statements[-1].body
        self.assertIs(type(cond), ast.IfDef)
        self.assertEqual((assign.name, follow.op), ("TOP", "COPY"))
        src=self.prefix+"Rule { "+self.op+" LEFT 1 2 INSIDE Mask }"
        self.assertEqual(self.tree(src).statements[-1].body[0].op,"INSIDE")

    def test_directions_and_duplicate_diagnostics(self):
        for tail, code, site in (("", "direction", self.op), (" LEFT 0 1", "distance", "0"),
                (" TOP (-2) 0", "distance", "(-2)"), (" BOTTOM 1 (-3)", "distance", "(-3)"),
                (" LEFT 1 2 LEFT 3 4", "duplicate", "LEFT 3 4"),
                (" LEFT 1 2 FACE LEFT 3 4 FACE", "duplicate", "LEFT 3 4 FACE"),
                (" TOP 1 1 FACE TOP 1 2 NOFACE TOP 2 3", "duplicate", "TOP 2 3"),
                (" RIGHT 1 1 EDGE EDGE", "duplicate", "EDGE")):
            self.assertEqual(self.findings(self.prefix+"R { "+self.op+tail+" }"),
                             [("semantic.directional_grid."+code,site)])
        self.assertFalse(self.findings(self.prefix+"R { "+self.op+" LEFT 1 0 FACE LEFT 2 3 NOFACE }"))
        shared=self.choice(self.op+" EDGE",self.op+" EDGE","TOP 1 0 EDGE")
        self.assertEqual(self.findings(shared),[("semantic.directional_grid.duplicate","EDGE")])
        partial=self.choice(self.op+" TOP 2 3 FACE",self.op+" LEFT 2 3","TOP 1 0 FACE")
        self.assertEqual(self.findings(partial),[("semantic.directional_grid.duplicate","TOP 1 0 FACE")])

    def test_precision_constants_and_references(self):
        base=self.prefix+"VARIABLE Pitch 0.00025\nX = "+self.op+" RIGHT (0.29 * 100) Pitch"
        self.assertEqual(self.findings(base),[("semantic.directional_grid.precision","Pitch")])
        self.assertEqual(self.findings(base+"\nPRECISION 2 8000"),[])
        self.assertEqual(self.findings(base+"\nVARIABLE P ENVIRONMENT\nPRECISION $P"),[])
        self.assertEqual(self.findings(base+"\n#IFDEF F\nPRECISION 4000\n#ENDIF"),[])
        self.assertEqual(self.findings(base.replace("Pitch","Cycle").replace("100) Cycle","100) Missing")),
                         [("semantic.reference.scalar_undefined","Missing")])
        self.assertEqual(self.findings(self.prefix+"R { "+self.op.replace("LAYER Mask",'LAYER "Absent"')+" LEFT 1 0 }"),
                         [("semantic.reference.undefined",'"Absent"')])

    def test_layer_kinds_and_branch_scopes(self):
        base=self.prefix+"E = W INSIDE EDGE Mask\nErr = "+self.op+" RIGHT 1 2\n"
        for operand,site in (("Err INSIDE OF LAYER Mask","Err"),("W INSIDE OF LAYER E","E")):
            self.assertEqual(self.findings(base+"R { OFFGRID DIRECTIONAL "+operand+" TOP 1 0 }"),
                             [("semantic.directional_grid.layer_kind",site)])
        text=self.choice("X = "+self.op,"X = "+self.op,"TOP 1 0 EDGE\nOFFGRID X 2 CENTERS EDGE")
        self.assertFalse(self.findings(text))
        text=text.replace("TOP 1 0 EDGE","TOP 1 0")
        self.assertEqual(self.findings(text),[("semantic.offgrid.layer_kind","X")])

    def test_recovery_keeps_next_definition(self):
        for tail in ("W LEFT 1 2", "W INSIDE OF LAYER", "W INSIDE OF LAYER Mask TOP 2",
                     "W INSIDE OF LAYER Mask TOP 2 3 FACE NOFACE", "W INSIDE OF LAYER Mask TOP 2 3 4"):
            text="R {\nBad = OFFGRID DIRECTIONAL "+tail+"\nKeep = W\n}"
            with self.assertRaises(ParseError):
                parse(text,strict=True)
            tree,ds=parse_with_diagnostics(text)
            self.assertTrue(ds)
            self.assertEqual(tree.statements[0].body[-1].name,"KEEP")

    def test_bad_shared_row_never_turns_into_standalone_expressions(self):
        for row in ("LEFT 1 2 3","LEFT 1 2 FACE NOFACE","TOP 1"):
            src=self.choice(self.op+" EDGE",self.op,row+"\nKeep = W")
            with self.assertRaises(ParseError):
                parse(src,strict=True)
            t, ds=parse_with_diagnostics(src)
            error, keep=t.statements[-1].body
            self.assertEqual((len(ds),type(error),keep.name),(1,ast.ErrorNode,"KEEP"))
            self.assertTrue(error.skipped_text.startswith("#IFDEF"))
            self.assertTrue(error.skipped_text.endswith(row))

    def test_conditional_direction_rows_belong_to_one_operation(self):
        for control in ("#IFDEF F", "#IFNDEF F", "#IFDEF_EXP F >= 3"):
            text = (self.prefix+"R {\n"+self.op+" EDGE\n"+control+
                    "\nLEFT (2 + 3) 0 FACE\n#ELSE\n#IFDEF G\nTOP 1 2\n#ELSE\nRIGHT 3 1 NOFACE\n#ENDIF\n#ENDIF\n"
                    "BOTTOM 2 1\nKeep = W\n}")
            op, keep = self.tree(text).statements[-1].body
            edge, choice, last = op.modifiers
            self.assertEqual((edge.kind, choice.directive, last.kind, keep.name), ("EDGE",control.split()[0],"BOTTOM","KEEP"))
            self.assertEqual(choice.source_text, text[text.index(control):text.rindex("#ENDIF")+6])
            left, = choice.then_body
            self.assertEqual((left.kind, [x.source_text for x in left.arguments]), ("LEFT", ["(2 + 3)","0","FACE"]))
            self.assertEqual(choice.else_body[0].else_body[0].source_text, "RIGHT 3 1 NOFACE")
            self.assertEqual(self.findings(text), [])

    def test_required_direction_checks_reachable_configurations(self):
        header = self.prefix+"R {\n"+self.op+"\n"
        partial = header+"#IFDEF F\nTOP 1 0\n#ELSE\nEDGE\n#ENDIF\n}"
        for strict, severity in ((False,"warning"), (True,"error")):
            d, = validate_svrf(partial, strict=strict, follow_includes=False).diagnostics
            self.assertEqual((d.code,d.severity,partial[d.start_offset:d.end_offset]),
                             ("semantic.directional_grid.conditional_direction",severity,partial[len(self.prefix)+4:-2]))
        both = header+"#IFDEF F\nTOP 1 0\n#ENDIF\n#IFNDEF F\nLEFT 1 0\n#ENDIF\n}"
        self.assertFalse(self.findings(both))
        dead = self.prefix+"#IFDEF F\nR {\n"+self.op+"\n#IFNDEF F\nLEFT 0 0\n#ENDIF\n}\n#ENDIF"
        d, = self.findings(dead)
        self.assertEqual(d, ("semantic.directional_grid.direction", self.op+"\n#IFNDEF F\nLEFT 0 0\n#ENDIF"))

    def test_duplicate_rows_require_a_common_reachable_path(self):
        head = self.prefix+"R {\n"+self.op+"\n"
        separate = head+"#IFDEF F\nLEFT 2 3 FACE\n#ELSE\nLEFT 3 3 NOFACE\n#ENDIF\nLEFT 1 0\n}"
        self.assertEqual(self.findings(separate), [])
        conflict = separate.replace("LEFT 1 0","LEFT 1 0 FACE")
        self.assertEqual(self.findings(conflict), [("semantic.directional_grid.duplicate","LEFT 1 0 FACE")])
        third = head+"#IFDEF F\nLEFT 2 3 FACE\n#ENDIF\n#IFDEF G\nLEFT 3 3 NOFACE\n#ENDIF\nLEFT 1 0\n}"
        self.assertEqual(self.findings(third), [("semantic.directional_grid.duplicate","LEFT 1 0")])
        shared = self.choice(self.op+" EDGE", self.op, "#IFDEF F\nTOP 2 0 EDGE\n#ELSE\nBOTTOM 3 0 EDGE\n#ENDIF")
        choice, = self.tree(shared).statements[-1].body
        self.assertEqual(choice.rows[0].then_body[0].kind,"TOP")
        d, = validate_svrf(shared, strict=True, follow_includes=False).diagnostics
        self.assertEqual((d.code,d.start_offset),("semantic.directional_grid.duplicate",shared.index("EDGE",shared.index("TOP"))))

    def test_conditional_scalar_values_and_layer_outputs(self):
        decl = self.prefix+"#IFDEF F\nVARIABLE Pitch 0.0001\n#ELSE\nVARIABLE Pitch 1\n#ENDIF\n"
        base = decl+"X = "+self.op+"\n#IFDEF F\nTOP Pitch 1 EDGE\n#ELSE\nLEFT Pitch 0\n#ENDIF\n"
        self.assertEqual(self.findings(base+"R { OFFGRID X 2 }"), [("semantic.directional_grid.precision","Pitch")])
        use = "#IFDEF F\nR { OFFGRID X 2 }\n#ELSE\nS { OFFGRID X 2 }\n#ENDIF"
        ds = validate_svrf(base+use, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code,d.start_offset) for d in ds], [
            ("semantic.directional_grid.precision",base.index("Pitch",base.index("TOP"))),
            ("semantic.offgrid.layer_kind",(base+use).rindex("X"))])
        unknown = base.replace("LEFT Pitch 0","LEFT Missing 0")
        self.assertEqual(self.findings(unknown)[-1],("semantic.reference.scalar_undefined","Missing"))

    def test_row_choice_recovery_and_independent_statements(self):
        head = self.prefix+"R {\n"+self.op+" TOP 3 0\n"
        for row in ("LEFT 1", "LEFT 1 2 3", "FACE", "RIGHT 1 2 FACE NOFACE"):
            text = head+"#IFDEF F\n"+row+"\n#ELSE\nBOTTOM 2 0\n#ENDIF\nKeep = W\nCOPY Keep\n}"
            with self.assertRaises(ParseError):
                parse(text,strict=True)
            t, ds = parse_with_diagnostics(text)
            error, keep, follow = t.statements[-1].body
            self.assertEqual((len(ds),type(error),keep.name,follow.op),(1,ast.ErrorNode,"KEEP","COPY"))
            self.assertTrue(error.skipped_text.startswith(self.op) and error.skipped_text.endswith("#ENDIF"))
        for independent in ("LEFT AND W","TOP = W","COPY W","LEFT 1 0\nCOPY W"):
            text = head+"#IFDEF F\n"+independent+"\n#ELSE\nCOPY Mask\n#ENDIF\n}"
            op, conditional = self.tree(text).statements[-1].body
            self.assertEqual(([r.kind for r in op.modifiers],type(conditional)),(["TOP"],ast.IfDef))

    def test_symbolic_rows_agree_with_explicit_preprocessing(self):
        options = (None, ("F",True), ("F",False), ("G",True), ("G",False))
        for conditions in product(options, repeat=3):
            for modes in (("", "FACE", "NOFACE"), ("FACE", "FACE", "NOFACE")):
                src = self.prefix+"R {\n"+self.op
                start = src.index(self.op)
                ranges = []
                for i, (cond, mode) in enumerate(zip(conditions,modes), 1):
                    if cond:
                        src += ("\n#IFDEF " if cond[1] else "\n#IFNDEF ")+cond[0]
                    src += "\n"
                    row = (f"LEFT {i} 0 "+mode).rstrip()
                    ranges.append((len(src),len(src)+len(row)))
                    src += row+("\n#ENDIF" if cond else "")
                end = len(src)
                src += "\n}"
                duplicate, missing = set(), False
                for f,g in product((False,True),repeat=2):
                    values = {"F":f, "G":g}
                    active = [i for i,c in enumerate(conditions) if c is None or values[c[0]] == c[1]]
                    missing |= not active
                    seen = []
                    for i in active:
                        if modes[i] in seen or len(seen) >= 2:
                            duplicate.add(i)
                        seen.append(modes[i])
                expected = [("semantic.directional_grid.duplicate","error",*ranges[i]) for i in duplicate]
                if missing:
                    expected.append(("semantic.directional_grid.conditional_direction","warning",start,end))
                diagnostics = validate_svrf(src,follow_includes=False).diagnostics
                self.assertEqual(sorted((d.code,d.severity,d.start_offset,d.end_offset) for d in diagnostics),
                                 sorted(expected), (conditions,modes))
