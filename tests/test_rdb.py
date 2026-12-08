import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


LAYERS = "LAYER Alpha 1\nLAYER Beta 2\nLAYER Gamma 3\n"
DEFAULTS = 'DFM DEFAULTS RDB GDS FILE "g.db"\nDFM DEFAULTS RDB OASIS FILE "o.db"\n'


class RdbTests(unittest.TestCase):
    def checked(self, source):
        t = parse(source, strict=True)
        self.assertTrue(t.structurally_equal(parse(SvrfPrinter().emit(t), strict=True)))
        return t

    def codes(self, source):
        return sorted(d.code for d in validate_svrf(source, strict=True, follow_includes=False).diagnostics)

    def test_ordinary_file_and_null_layer_roles(self):
        for layer, dest, sep in product(("Alpha", '(FLATTEN (Alpha OR Beta))'), ("Mixed.rdb", '"NULL"', "NULL"),
                                        (" ", "\n", "\r\n // separate fields\r\n")):
            s = LAYERS + "R {\n" + sep.join(("DFM", "RDB", layer, dest, "Beta", "NODAL", "OTHER")) + "\n COPY Gamma\n}"
            op, following = self.checked(s).statements[-1].body
            self.assertEqual(([v.source_text for v in op.operands], following.op), ([layer, "Beta"], "COPY"))
            self.assertEqual((op.modifiers[0].kind, op.modifiers[0].value, op.modifiers[0].source_text),
                             ("NULL" if dest == "NULL" else "FILE", None if dest == "NULL" else dest.strip('"'), dest))
            self.assertEqual(op.modifiers[1].keywords, ["NODAL", "OTHER"])
            self.assertEqual(self.codes(s), [])

    def test_annotations_and_positional_options(self):
        s = (LAYERS + 'VARIABLE Limit 4\nR { DFM RDB Alpha ${OUT}/%_t_.Mix Beta SAME CELL ABUT ALSO '
             'ANNOTATE [ Mixed = "A B" ] COMMENT first COMMENT "another line" CHECKNAME "Rule Key"\nMAXIMUM Limit*2 }')
        op, = self.checked(s).statements[-1].body
        self.assertEqual(op.modifiers[0].value, "${OUT}/%_t_.Mix")
        annotation = op.modifiers[3].arguments[0].items
        self.assertEqual((annotation[0].value, annotation[1].text, annotation[2].value), ("Mixed", "=", "A B"))
        self.assertEqual(self.codes(s), [])
        for binary, dest in product(("GDS", "OASIS"), ('"pipe print"', '"DEFAULT"', "DEFAULT", "DEFAULT/name.db")):
            s = DEFAULTS + LAYERS + f'R {{ DFM RDB {binary} {dest} Alpha 4 0\n Beta 6\n Gamma PREFIX "Cell" FILLONLY\n AUTOREF }}'
            op, = self.checked(s).statements[-1].body
            self.assertEqual(op.op, "DFM RDB " + binary)
            self.assertEqual(op.modifiers[0].kind, "DEFAULT" if dest == "DEFAULT" else "PIPE" if dest == '"pipe print"' else "FILE")
            self.assertEqual([(r.layer.name, r.number.value if r.number else None, r.datatype.value if r.datatype else None)
                              for r in op.operands], [("ALPHA", 4, 0), ("BETA", 6, None), ("GAMMA", None, None)])
            self.assertEqual(self.codes(s), [])
        for dest in ("NULL/log.rdb", "TOP/log.rdb"):
            s = LAYERS + f'R {{ DFM RDB Alpha {dest} CHECKNAME TOP/Result }}'
            out, clause = self.checked(s).statements[-1].body[0].modifiers
            self.assertEqual((out.kind, out.value, clause.arguments[0].value), ("FILE", dest, "TOP/Result"))

    def test_option_contracts(self):
        for tail, expected in (
                ("Alpha file Beta Gamma TRANSITION", []), ("Alpha file Beta TRANSITION", ["semantic.rdb.layer_count"]),
                ("Alpha file Beta Gamma NODAL ALL TRANSITION", ["semantic.rdb.option_conflict"]),
                ("Alpha file ALL CELLS NODAL", []), ("Alpha file NODAL ALL CELLS", []),
                ("Alpha file NODAL OTHER", ["semantic.rdb.layer_count"]), ("Alpha file ABUT ALSO", ["semantic.rdb.layer_count"]),
                ("Alpha file Beta CELL SPACE", ["semantic.rdb.layer_count"]), ("Alpha file CSG TOP", []),
                ("Alpha file CSG Beta", ["semantic.rdb.layer_count"]), ("Alpha NULL Beta NODAL ALL", []),
                ("Alpha file MAXIMUM -1", ["semantic.rdb.maximum"]), ("Alpha file MAXIMUM 1.5", ["semantic.rdb.maximum"]),
                ("Alpha file MAXIMUM Absent", ["semantic.reference.scalar_undefined"]),
                ("OASIS DEFAULT Alpha -1 2.5", ["semantic.rdb.layer_mapping"] * 2)):
            with self.subTest(tail=tail):
                s = DEFAULTS + LAYERS + "R { DFM RDB " + tail + " }"
                self.checked(s)
                self.assertEqual(self.codes(s), expected)
        self.assertEqual(self.codes(LAYERS + 'X = DFM RDB Alpha "x"'), ["semantic.rdb.scope"])
        self.assertEqual(self.codes('DMACRO Writer Arg { DFM RDB Arg "x" }'), [])

    def test_conditional_format_and_branch_local_rows(self):
        header = '#IFNDEF Mode\nDFM RDB GDS "First.db"\n#ELSE\nDFM RDB OASIS DEFAULT\n#ENDIF'
        rows = '#IFDEF F\n Alpha 2 0\n #IFNDEF G\n Beta 3 1\n #ENDIF\n#ELSE\n Gamma 4 2\n#ENDIF'
        for opening in (header, 'DFM RDB GDS DEFAULT'):
            s = DEFAULTS + LAYERS + f'R {{\n{opening}\n{rows}\nAlpha 7 1\n AUTOREF\n COPY Beta\n}}'
            op, following = self.checked(s).statements[-1].body
            self.assertEqual((sum(isinstance(n, ast.RdbLayerMapping) for n in op.walk()), following.op), (4, "COPY"))
            if opening == header:
                choice = op.modifiers[0].selector
                self.assertTrue(choice.negated)
                self.assertEqual([b[0].format for b in (choice.then_body, choice.else_body)], ["GDS", "OASIS"])
            self.assertEqual(self.codes(s), [])
        s = LAYERS + 'R { DFM RDB GDS DEFAULT Alpha 2\n#IFDEF F\n COPY Beta\n#ENDIF\n}'
        op, cond = self.checked(s).statements[-1].body
        self.assertEqual(len(op.operands), 1)
        self.assertIsInstance(cond, ast.IfDef)
        s = 'R {\n#IFDEF F\nDFM RDB GDS DEFAULT A 1\n#ELSE\nDFM RDB OASIS DEFAULT B 2\n#ENDIF\n}'
        cond, = self.checked(s).statements[0].body
        self.assertIsInstance(cond, ast.IfDef)

    def test_invalid_fields_do_not_consume_the_following_assignment(self):
        for tail in ("", 'Alpha ""', "Alpha NULL NOEMPTY", "Alpha file TOP NOPSEUDO",
                     "Alpha file ALL CELLS TRANSITION", "Alpha file CHECKNAME", "Alpha NULL ANNOTATE [",
                     'Alpha file ANNOTATE [ "Key" = "Value"', "Alpha file MAXIMUM", 'GDS "PIPE"',
                     "GDS DEFAULT", "GDS DEFAULT Alpha AUTOREF PROPERTIES", "Alpha file Beta CSG"):
            with self.subTest(tail=tail):
                s = f'R {{\n DFM RDB {tail}\n Next = Alpha\n COPY Next\n}}'
                with self.assertRaises(ParseError):
                    parse(s, strict=True)
                tree, diagnostics = parse_with_diagnostics(s)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, nxt, following = tree.statements[0].body
                self.assertEqual((type(bad), nxt.name, following.op), (ast.ErrorNode, "NEXT", "COPY"))

    def test_filename_defaults_follow_source_order_and_guards(self):
        write = 'R { DFM RDB Alpha }'
        setfile, unset = 'DFM DEFAULTS RDB FILE "Mixed"\n', 'DFM DEFAULTS RDB NOFILE\n'
        for before, expected in (("", "semantic.rdb.missing_destination"), (setfile, None),
                                 (setfile+unset, "semantic.rdb.missing_destination"),
                                 ('DFM DEFAULTS RDB CHECKNAME "FILE"\n', "semantic.rdb.missing_destination"),
                                 ('#IFDEF F\n'+setfile+'#ENDIF\n', "semantic.rdb.conditional_destination"),
                                 (setfile+'#IFDEF F\n'+unset+'#ENDIF\n', "semantic.rdb.conditional_destination"),
                                 ('#IFDEF F\n'+setfile+'#ELSE\n'+setfile+'#ENDIF\n', None)):
            src = LAYERS + before + write + "\n" + setfile
            op, = self.checked(src).statements[-2].body
            self.assertEqual((op.modifiers[0].kind, op.modifiers[0].source_text), ("INHERITED", ""))
            self.assertEqual(self.codes(src), [expected] if expected else [])
        self.assertEqual(self.codes(LAYERS + 'DFM DEFAULTS RDB FILE NULL\nR { DFM RDB Alpha NOEMPTY }'),
                         ["semantic.rdb.default_option"])
        self.assertEqual(self.codes(LAYERS + 'DFM DEFAULTS RDB FILE "NULL"\nR { DFM RDB Alpha NOEMPTY }'), [])
        self.assertEqual(self.codes(LAYERS + setfile + 'R { DFM RDB GDS DEFAULT Alpha }'), ["semantic.rdb.missing_destination"])
        self.assertEqual(self.codes(LAYERS + DEFAULTS + write), ["semantic.rdb.missing_destination"])
        self.assertEqual(self.codes('DMACRO Write Arg { DFM RDB Arg }'), [])

    def test_file_only_option_with_conditional_null(self):
        null = 'DFM DEFAULTS RDB FILE NULL\n'
        file = 'DFM DEFAULTS RDB FILE "NULL"\n'
        for yes, no, code in ((file, null, "semantic.rdb.conditional_option"),
                              (null, file, "semantic.rdb.conditional_option"),
                              (null, null, "semantic.rdb.default_option"),
                              (file, file, None)):
            before = LAYERS + "#IFDEF Choice\n" + yes + "#ELSE\n" + no + "#ENDIF\n"
            source = before + "R { DFM RDB Alpha NOEMPTY }"
            for strict in (False, True):
                with self.subTest(yes=yes, no=no, strict=strict):
                    result = validate_svrf(source, strict=strict, follow_includes=False)
                    severity = "error" if strict or yes == no else "warning"
                    self.assertEqual([(d.code, d.severity, source[d.start_offset:d.end_offset]) for d in result.diagnostics],
                                     [(code, severity, "NOEMPTY")] if code else [])
            self.assertEqual(self.codes(before + 'R { DFM RDB Alpha COMMENT "note" }'), [])
            self.assertEqual(self.codes(before + file + 'R { DFM RDB Alpha NOEMPTY }'), [])
        self.assertEqual(self.codes(null + 'DMACRO Write Arg { DFM RDB Arg NOEMPTY }'), [])
