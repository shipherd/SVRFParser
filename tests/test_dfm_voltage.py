"""Voltage clauses must stay attached to the right operation across physical lines."""
import unittest

from svrf_parser import ast, parse, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


class VoltageTests(unittest.TestCase):
    declarations = "LAYER M 1\nLAYER B 2\nLAYER N 3\nLAYER S 4\nVARIABLE LIMIT 4\n"
    params = 'DVPARAMS N "PropLow" (-2) MaxProp (LIMIT + 1) "Sync ID"'

    def read(self, source):
        p = parse(source, strict=True)
        self.assertTrue(p.structurally_equal(parse(SvrfPrinter().emit(p), strict=True)))
        return p

    def test_fields_across_lines_are_not_separate_checks(self):
        words = ["DFM", "DV", "M", "B", "<", "LIMIT", "SINGULAR", "NOT", "CONNECTED", "DVPARAMS", "N",
                 '"PropLow"', "(-2)", "MaxProp", "(LIMIT + 1)", '"Sync ID"', ">", "1", "<=", "LIMIT", "ANNOTATE", "NETS"]
        for sep in (" ", "\n", " \r\n  "):
            source = self.declarations + "R {\nOUT = "+sep.join(words)+"\nCOPY OUT\n}"
            rule = self.read(source).statements[-1]
            self.assertEqual(len(rule.body), 2)
            op = rule.body[0].expression
            self.assertEqual([v.name for v in op.operands], ["M", "B"])
            self.assertEqual([(c.op,c.value.name) for c in op.constraints], [("<","LIMIT")])
            v, = [m for m in op.modifiers if isinstance(m, ast.VoltageParameters)]
            self.assertEqual((v.net_layer.name, v.min_property.value, v.min_default.value, v.max_property.value,
                              v.max_default.op, v.sync_property.value), ("N", "PropLow", -2, "MaxProp", "+", "Sync ID"))
            self.assertEqual([c.op for c in v.constraints], [">", "<="])
            self.assertEqual((v.min_property.start_offset, v.sync_property.end_offset),
                             (source.index('"PropLow"'), source.index('"Sync ID"')+9))
            self.assertEqual([m.kind for m in op.modifiers if isinstance(m, ast.VoltageOption)],
                             ["SINGULAR", "NOT CONNECTED", "ANNOTATE NETS"])
            self.assertFalse(validate_svrf(source, strict=True, follow_includes=False).diagnostics)

    def test_per_layer_sources_and_priority(self):
        src = ("DFM DV M WITH DEFAULT VOLTAGES B WITH VOLTAGE PROPERTIES MinB MaxB < 2 "
               + self.params + " > 0 EXCLUDE SHIELDED BY RESTRICTED S WITH VOLTAGE PROPERTIES LowS HighS")
        op = self.read(src).statements[0]
        self.assertEqual([(v.layer.name, v.mode, [p.value for p in v.properties]) for v in op.operands],
                         [("M","WITH DEFAULT VOLTAGES",[]), ("B","WITH VOLTAGE PROPERTIES",["MinB","MaxB"])])
        shield, = op.modifiers[-1].arguments
        self.assertEqual((shield.layer.name, shield.properties[0].value), ("S", "LowS"))
        op = self.read("DFM DV OVERRIDE M B > S > N M "+self.params+" INVALID S").statements[0]
        self.assertEqual([(x.layer.name,x.source_text) for x in op.operands if isinstance(x,ast.VoltageLayer)],
                         [("S","> S"),("N","> N")])
        self.assertEqual(op.modifiers[0].constraints, [])
        op = self.read("DFM DV OVERRIDE CMACRO G A B SELECTED M").statements[0]
        self.assertEqual((len(op.operands[0].arguments), op.modifiers[0].kind), (2, "SELECTED"))

    def test_literal_reports_and_boundaries(self):
        for filename, want in (("Reports/Mixed.Rdb", "Reports/Mixed.Rdb"), ('"Two Words.DB"', "Two Words.DB"),
                               ("${RESULTS}/Case.Db", "${RESULTS}/Case.Db")):
            r = self.read("R { DFM DV ANALYZE M B\nRDB "+filename+" NOPSEUDO MAXIMUM ALL\nCOPY B }").statements[0]
            self.assertEqual(len(r.body), 2)
            self.assertEqual([m.kind for m in r.body[0].modifiers], ["RDB","NOPSEUDO","MAXIMUM ALL"])
            self.assertEqual(r.body[0].modifiers[0].arguments[0].value, want)
        r = self.read("R { DFM DV M < 1 "+self.params+" > 0\nANNOTATE = COPY M\n}").statements[0]
        self.assertEqual(r.body[1].name, "ANNOTATE")
        source = "R {\nDVPARAMS N low 0 high 1 sync > 0\n}"
        self.assertEqual(self.read(source).statements[0].body[0].keywords, ["DVPARAMS"])

    def test_validator_checks_only_proven_values(self):
        cases = (
            ("DFM DV M <= 1 "+self.params+" > 1 <= 5", []),
            ("DFM DV M < (-1) "+self.params+" > 0", [("semantic.dv.distance","< (-1)")]),
            ("DFM DV M < 2 "+self.params+" < 1", [("semantic.dv.voltage","< 1")]),
            ("DFM DV M < 2 "+self.params+" == 0 MEASURE ALL", [("semantic.dv.two_layers","MEASURE ALL")]),
            ("DFM DV M WITH DEFAULT VOLTAGES < 2 "+self.params+" >= 1 NOT CONNECTED",
             [("semantic.dv.source","NOT CONNECTED")]),
            ("DFM DV M < 2 "+self.params+' > 1 EXCLUDE SHIELDED BY "m" WITH DEFAULT VOLTAGES',
             [("semantic.dv.shield_source",'"m" WITH DEFAULT VOLTAGES')]),
            ("DFM DV INTERACT S M "+self.params+" > 0 MAXIMUM (2 - 2)", [("semantic.dv.maximum","(2 - 2)")]),
            ("DFM DV INTERACT S WITH DEFAULT VOLTAGES M "+self.params+" > 0",
             [("semantic.dv.source","S WITH DEFAULT VOLTAGES")]),
            ("DFM DV INTERACT S M "+self.params+" > 0 MAXIMUM LIMIT REPORT OVERCONNECTED", []),
            ("DFM DV ANALYZE M RDB Mixed.Db OVERRIDE DVLAYER", [("semantic.dv.mode","DVLAYER")]),
            ("DFM DV OVERRIDE M INVALID M SELECTED M", [("semantic.dv.mode","SELECTED M")]),
        )
        for row, want in cases:
            with self.subTest(row=row):
                src = self.declarations+row
                self.read(src)
                for strict in (False,True):
                    ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                    self.assertEqual([(d.code,src[d.start_offset:d.end_offset]) for d in ds], want)
                    self.assertTrue(all(d.severity=="error" for d in ds))

    def test_recovery_never_uses_a_new_definition_as_a_field(self):
        for broken in ("DFM DV M < 1 DVPARAMS", "DFM DV M < 1 DVPARAMS N low 0 high", "DFM DV OVERRIDE M >",
                       "DFM DV INTERACT S M DVPARAMS N lo 0 hi 3 sync >"):
            for tail in ("AFTER = COPY M", "AFTER { COPY M }"):
                src = "OUT = "+broken+"\n"+tail
                with self.subTest(broken=broken,tail=tail):
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    statements = parse(src).statements
                    self.assertIsInstance(statements[-2], ast.ErrorNode)
                    self.assertEqual(statements[-1].name, "AFTER")

    def test_conditional_parameters_stay_with_the_operation(self):
        a = self.params + " > 0 ANNOTATE NETS OVERRIDE S"
        b = self.params + " == 1 ANNOTATE NETS"
        for prefix, suffix in (("", ""), ("(", "\n)")):
            source = self.declarations + "R {\nV = " + prefix + "DFM DV M B < 2\n#IFDEF F\n" + a + "\n#ELSE\n" + b
            source += "\n#ENDIF" + suffix + "\nCOPY V\n}"
            rule = self.read(source).statements[-1]
            self.assertEqual(len(rule.body), 2)
            control, = rule.body[0].expression.modifiers
            self.assertIsInstance(control, ast.IfDef)
            self.assertEqual((control.name, control.negated), ("F", False))
            for arm, text, expected in ((control.then_body, a, [">", "ANNOTATE NETS", "OVERRIDE"]),
                                        (control.else_body, b, ["==", "ANNOTATE NETS"])):
                params, *opts = arm
                self.assertIsInstance(params, ast.VoltageParameters)
                self.assertEqual(params.start_offset, source.index(text))
                self.assertEqual([params.constraints[0].op, *(m.kind for m in opts)], expected)
            self.assertFalse(validate_svrf(source, strict=True, follow_includes=False).diagnostics)

    def test_guard_coverage_and_conflicts(self):
        p = self.params + " > 1"
        cases = [
            ("DFM DV M < 2\n#IFDEF F\n" + p + "\n#ENDIF", "semantic.dv.conditional_parameters"),
            ("DFM DV M < 2\n#IFDEF F\n" + p + "\n#ENDIF\n#IFNDEF F\n" + p + "\n#ENDIF", None),
            ("DFM DV M < 2\n#IFDEF F\n#IFDEF_EXP ENV VALUE\n" + p + "\n#ELSE\n" + p + "\n#ENDIF\n#ELSE\n" + p + "\n#ENDIF\nANNOTATE NETS", None),
            ("DFM DV M < 2\n#IFDEF F\nANNOTATE\n#ENDIF\n" + p, None),
            ("DFM DV ANALYZE M\n#IFDEF F\nRDB A.db DVLAYER\n#ELSE\nRDB B.db LOCALIZE\n#ENDIF", None),
            ("DFM DV ANALYZE M\n#IFDEF F\nRDB A.db\n#ELSE\nNOPSEUDO\n#ENDIF", "semantic.dv.conditional_report"),
            ("DFM DV OVERRIDE M\n#IFDEF F\nSELECTED N\n#ELSE\nINVALID B\n#ENDIF", None),
            ("DFM DV OVERRIDE M\n#IFDEF F\nSELECTED N\n#ENDIF\nINVALID B", "semantic.dv.mode"),
            ("#IFDEF F\nLAYER GUARDED 8\n#ENDIF\nDFM DV M < 2\n#IFDEF F\n" + p.replace("DVPARAMS N","DVPARAMS GUARDED")
             + "\n#ELSE\n" + p + "\n#ENDIF", None),
        ]
        for row, code in cases:
            with self.subTest(row=row):
                src = self.declarations + row
                self.read(src)
                for strict in (False, True):
                    ds = validate_svrf(src, strict=strict, follow_includes=False).diagnostics
                    self.assertEqual([d.code for d in ds], [code] if code else [])
                    if code:
                        self.assertEqual(ds[0].severity, "error" if strict or code.endswith("mode") else "warning")

    def test_mixed_block_is_not_claimed(self):
        for body in ("COPY M", "AFTER = COPY M", self.params + " > 1\nCOPY B", "#DEFINE FLAG"):
            source = self.declarations + "R {\nDFM DV M < 1 " + self.params + " > 0\n#IFDEF F\n" + body + "\n#ENDIF\nCOPY M\n}"
            rule = self.read(source).statements[-1]
            self.assertEqual(len(rule.body), 3)
            self.assertIsInstance(rule.body[1], ast.IfDef)
            self.assertFalse(any(isinstance(m, ast.IfDef) for m in rule.body[0].modifiers))

    def test_nested_operation_keeps_the_outer_predicate(self):
        defs = self.declarations + "#IFDEF F\nLAYER GUARDED 8\n#ENDIF\n"
        op = ("DFM DV M < 1\n#IFDEF F\n" + self.params.replace("DVPARAMS N", "DVPARAMS GUARDED") +
              " > 0\n#ENDIF\n#IFNDEF F\n" + self.params + " > 0\n#ENDIF\n")
        for shape in ("OUT = COPY ({})", "OUT = M OR ({})", "R {{\nCOPY ({})\n}}"):
            with self.subTest(shape=shape):
                src = defs + shape.format(op)
                self.read(src)
                self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)
