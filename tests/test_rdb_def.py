import unittest

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from svrf_parser.rdb_def import DEF_GROUPS, DEF_OPTIONS


DEFS = 'LAYER A 1\nLAYER B 2\nLAYER C 3\nLAYER H 4\nVARIABLE Tolerance 1\n'


def operation(clauses, layers="A", file="result.def"):
    return f'DFM RDB DEF {file} {layers}\n{clauses}'


def deck(clauses, layers="A"):
    return DEFS + 'Report {\n' + operation(clauses, layers) + '\n}'


class RdbDefTests(unittest.TestCase):
    def test_options_roundtrip_and_expression_roles(self):
        rows = ('LAYERMAP "layer map" NET:VIA_BOT A\nLAYERMAP Cut NET:VIA_CUT:013 B\n'
                'LAYERMAP Top NET:VIA_TOP C\nLAYERMAP Extra FILLOPC:000 A')
        options = '\n'.join((rows, 'ANNOTATEOBJECT NETS VIAS FILLS', 'ANNOTATECUTSIZE NO',
                              'COMPONENTS FN FIXED A H CELLNAME CellX PREFIX Inst MASKSHIFT 05',
                              'COMPONENTMASKSHIFT bottom Cut Top', 'DEFMODE ENH',
                              'ARRAYVIASPACING Cut Tolerance', 'DETECTARRAYVIAS YES', 'DIEAREA (-1.25 *) (* +2)',
                              'VIAAUTOFIX FIX -0.25 1', 'INPUTDEF data/input.def', 'INPUTLEF "TECH.LEF"',
                              'NETPROPERTYNAME "n"', 'NEWNETMODE SPECIALNETS POWER GROUND',
                              'OUTPUTDEFPRECISION 200', 'OUTPUTLEFPRECISION 1000', 'OUTPUTLEF "via.lef"',
                              'RDBPATH $OUTPUT/db', 'SUMMARYREPORT info.txt', 'VIAMODE NEWLEF',
                              'VIANAMEPREFIX gen', 'VIASTACK "layer map" Cut Top VIAPREFIX Local',
                              'SPECIALNETATTRIBUTES SHAPE STRIPE FOLLOWPIN', 'WIRINGMODE FIXED SHIELD "N e t" NONE'))
        s = deck(options, "A B C H")
        tree = parse(s, strict=True)
        op, = tree.statements[-1].body
        m = op.modifiers[1:]
        clauses = {c.keywords[0]: c for c in m if isinstance(c, ast.DfmClause)}
        self.assertEqual(set(clauses) | {"LAYERMAP", "NETMODE", "INCOMPLETEVIAMODE"}, set(DEF_OPTIONS))
        self.assertEqual([c.mask.text if c.mask else None for c in m[:4]], [None, "013", None, "000"])
        self.assertEqual(s[m[1].mask.start_offset:m[1].mask.end_offset], "013")
        self.assertEqual(clauses["COMPONENTS"].arguments[-1].arguments[0].text, "05")
        first, second = clauses["DIEAREA"].arguments
        self.assertEqual((first.x.value, first.y.text, second.x.text, second.y.value), (-1.25, "*", "*", 2))
        ctx = annotate_expression_contexts(tree)
        for node, role in ((m[0].output, "literal"), (m[0].layer, "layer"), (op.operands[-1], "layer"),
                           (clauses["ARRAYVIASPACING"].arguments[0], "literal"),
                           (clauses["ARRAYVIASPACING"].arguments[1], "scalar"), (first.x, "scalar"),
                           (clauses["COMPONENTS"].arguments[1], "layer")):
            self.assertEqual(ctx.semantic_context_for(node), role)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        self.assertFalse(validate_svrf(s, strict=True, follow_includes=False).diagnostics)

    def test_every_object_type_and_mask(self):
        for obj in DEF_GROUPS["objects"].split():
            for suffix in ("", ":013"):
                src = deck(f"LAYERMAP lower {obj}{suffix} A\nNETPROPERTYNAME prop")
                tree = parse(src, strict=True)
                row = tree.statements[-1].body[0].modifiers[1]
                self.assertEqual((row.output.value, row.object_type, row.mask.text if row.mask else None, row.layer.name),
                                 ("lower", obj, suffix[1:] or None, "A"))
                self.assertFalse(validate_svrf(src, strict=True).diagnostics)

    def test_field_boundaries_and_quoted_names(self):
        for sep in (" ", "\n", "\r\n/* split */\r\n"):
            src = ('LAYER "LAYermap" 4\nR {\n' + sep.join(['DFM', 'RDB', 'DEF', '"D"', '"LAYermap"', 'LAYERMAP',
                    '"DEFMODE"', 'BLOCKAGE', '"LAYermap"', 'COMPONENTMASKSHIFT', 'out'])
                   + ' COPY "LAYermap"\n}\nNext { COPY "LAYermap" }')
            tree = parse(src, strict=True)
            op, after = tree.statements[1].body
            self.assertEqual((after.op, tree.statements[-1].name), ("COPY", "NEXT"))
            self.assertEqual(op.modifiers[1].layer.value, "LAYermap")
            self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
            self.assertFalse(validate_svrf(src, strict=True).diagnostics)

    def test_malformed_rows_recover_without_inventing_statements(self):
        for bad in ("LAYERMAP Out NET:TYPO A", "LAYERMAP Out NET A", "LAYERMAP Out FILL:1.5 A",
                    "LAYERMAP Out FILLOPC:ROUTING A", "LAYERMAP Out BLOCKAGE: A", "DIEAREA (* 0)",
                    "INPUTLEF", "VIAAUTOFIX FIX 2", 'WIRINGMODE SHIELD bare', "SPECIALNETATTRIBUTES SHAPE",
                    "DEFMODE typo", "COMPONENTS N A B MASKSHIFT -2"):
            for next_stmt in ("COPY A", "After = B"):
                s = DEFS + "R {\n" + operation(bad+"\nLAYERMAP Tail FILL B\n"+next_stmt, "A B") + "\n}\nNext { COPY A }"
                with self.subTest(bad=bad, next_stmt=next_stmt):
                    with self.assertRaises(ParseError):
                        parse(s, strict=True)
                    tree, ds = parse_with_diagnostics(s)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    broken, after = tree.statements[-2].body
                    self.assertIsInstance(broken, ast.ErrorNode)
                    self.assertTrue(broken.source_text.endswith("LAYERMAP Tail FILL B"))
                    self.assertNotIsInstance(after, ast.ErrorNode)
                    self.assertEqual(tree.statements[-1].name, "NEXT")

    def test_orphan_suboptions_cannot_become_statements(self):
        for tail in ("CELLNAME CellX", "PREFIX Inst", "MASKSHIFT 01", "VIAPREFIX Local"):
            for sep in (" ", "\n", "\r\n/* split */\r\n"):
                with self.subTest(tail=tail, sep=sep):
                    src = deck("LAYERMAP Out FILL A" + sep + tail + "\nCOPY A")
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    broken, after = tree.statements[-1].body
                    self.assertIsInstance(broken, ast.ErrorNode)
                    self.assertTrue(broken.source_text.endswith(tail))
                    self.assertEqual(after.op, "COPY")

        src = deck("LAYERMAP Out FILL A\nPREFIX = A") + "\nVIAPREFIX { COPY A }"
        tree = parse(src, strict=True)
        self.assertEqual(tree.statements[-2].body[1].name, "PREFIX")
        self.assertEqual(tree.statements[-1].name, "VIAPREFIX")

        src = "LAYER PREFIX 5\n" + deck("LAYERMAP Out FILL A\nPREFIX AND B")
        op, after = parse(src, strict=True).statements[-1].body
        self.assertEqual((op.op, after.op, after.left.name), ("DFM RDB DEF", "AND", "PREFIX"))
        self.assertFalse(validate_svrf(src, strict=True, follow_includes=False).diagnostics)

    def test_recovery_keeps_wrapped_map_fields_but_not_a_net_operation(self):
        for row in ("LAYERMAP\nCut NET:VIA_CUT A", "LAYERMAP Out\nNET:ROUTING A",
                    "LAYERMAP Out\nNET\n: VIA_CUT:013 A", "VIASTACK Bot\nCut Top"):
            with self.subTest(row=row):
                src = deck('DEFMODE bad\n' + row + '\nNET A "signal"\nCOPY A')
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                broken, net, after = tree.statements[-1].body
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertTrue(broken.source_text.endswith(row))
                self.assertEqual((net.op, after.op), ("NET", "COPY"))

    def test_semantic_constraints_and_diagnostic_spans(self):
        for options, code, where in (
                ("ARRAYVIASPACING Out 0", "option_conflict", "ARRAYVIASPACING Out 0"),
                ("DETECTARRAYVIAS YES ARRAYVIASPACING O -1", "spacing", "-1"),
                ("DETECTARRAYVIAS YES ARRAYVIASPACING O 0 ARRAYVIASPACING O 2", "spacing_layer", "O"),
                ("SPECIALNETATTRIBUTES SHAPE RING", "option_conflict", "SPECIALNETATTRIBUTES SHAPE RING"),
                ("OUTPUTLEF out.lef", "option_conflict", "OUTPUTLEF out.lef"),
                ("OUTPUTDEFPRECISION 1.5", "precision", "1.5"), ("OUTPUTLEFPRECISION 10", "precision", "10"),
                ("OUTPUTDEFPRECISION 400 VIAMODE NEWLEF OUTPUTLEFPRECISION 1000", "precision", "400"),
                ("COMPONENTS A", "component_count", "COMPONENTS A"),
                ("COMPONENTS A B COMPONENTS C A", "component_layer", "A"),
                ("COMPONENTMASKSHIFT Out COMPONENTS A H MASKSHIFT 00", "maskshift", "00"),
                ("COMPONENTMASKSHIFT Out COMPONENTS A H MASKSHIFT 6", "maskshift", "6"),
                ("LAYERMAP X FILL H2", "input", "H2"),
                ("INCOMPLETEVIAMODE IGNORE VIAAUTOFIX FIX", "duplicate_option", "VIAAUTOFIX FIX"),
                ('VIANAMEPREFIX "A-B"', "via_prefix", '"A-B"'),
                ('VIANAMEPREFIX "via\u2003tag"', "via_prefix", '"via\u2003tag"'),
                ('COMPONENTS B A LAYERMAP Second FILL B', "hierarchy_map", "COMPONENTS B A"),
                ("VIASTACK Bot Cut Top", "via_map", "VIASTACK Bot Cut Top"),
                ("NETMODE NETS CLOCK", "example_spelling", "NETMODE NETS CLOCK")):
            with self.subTest(options=options):
                s = 'LAYER H2 9\n' + deck("LAYERMAP Out FILL A\n"+options, "A B C H")
                for strict in (False, True):
                    result = validate_svrf(s, strict=strict, follow_includes=False)
                    level = "warning" if not strict and code in {"example_spelling", "via_map"} else "error"
                    self.assertEqual([(d.code, d.severity, s[d.start_offset:d.end_offset]) for d in result.diagnostics],
                                     [("semantic.rdb.def_"+code, level, where)])
        for body, code in (("DEFMODE FULL", "missing_map"), ("LAYERMAP O NET:ROUTING A", "net_property")):
            self.assertEqual([d.code for d in validate_svrf(deck(body)).diagnostics], ["semantic.rdb.def_"+code])

    def test_shared_outputs_branch_guards_and_external_names(self):
        def rule(name, layer, path="out.def", masks=""):
            return name+" {\n"+operation("LAYERMAP external FILL "+layer+masks, layer, path)+"\n}"
        a, b = rule("First", "A"), rule("Second", "A")
        for source, code, severity in (
                (a+"\n"+b, "shared_input", "error"), (a+"\n"+rule("Second", "B"), None, None),
                (rule("First", "A", "stem")+"\n"+rule("Second", "A", "stem")+'\nVARIABLE stem "out"', "shared_input", "error"),
                ('VARIABLE stem "out"\n'+rule("First", "A", "stem")+"\n"+rule("Second", "A", "stem"), None, None),
                (a+"\n"+rule("Second", "A", "Out.def"), None, None),
                ("#IFDEF Flag\n"+a+"\n#ENDIF\n"+b, "shared_input", "warning"),
                ("#IFDEF Flag\n"+a+"\n#ELSE\n"+b+"\n#ENDIF", None, None),
                ("#IFDEF Flag\n"+a+"\n#ELSE\n"+b+"\n#ENDIF\n"+rule("Third", "A"), "shared_input", "error"),
                (rule("First", "A", "$Dest")+"\n"+rule("Second", "A", "$Dest"), None, None),
                (rule("First", "A", masks="\nCOMPONENTMASKSHIFT Lo Hi")+"\n"+
                 rule("Second", "B", masks="\nCOMPONENTMASKSHIFT Hi Lo"), "mask_layers", "error")):
            ds = validate_svrf(DEFS+source, follow_includes=False).diagnostics
            self.assertEqual([(d.code, d.severity) for d in ds], [("semantic.rdb.def_"+code, severity)] if code else [])

    def test_prefix_registry_and_fill_via_stacks(self):
        def writer(rule, cut, prefix, global_prefix=""):
            rows = "\n".join("LAYERMAP "+out+" FILL:VIA_"+role+" A" for out, role in
                             (("Bot", "BOT"), (cut, "CUT"), ("Top", "TOP")))
            return rule+" {\n"+operation(rows+"\nNETPROPERTYNAME n\nVIASTACK Bot "+cut+" Top VIAPREFIX "+prefix+
                                       global_prefix, file=rule+".def")+"\n}"
        a = writer("First", "CutA", "ViaA")
        for s, expected in ((writer("Other", "CutA", "ViaA", "\nVIANAMEPREFIX ViaA"), 1),
                            (a+"\n"+writer("Other", "CutA", "ViaA"), 0), (a+"\n"+writer("Other", "CutB", "ViaA"), 1),
                            (a+"\n"+writer("Other", "CutA", "ViaB"), 1)):
            ds = validate_svrf(DEFS+s, strict=True).diagnostics
            self.assertEqual([d.code for d in ds], ["semantic.rdb.def_via_prefix"]*expected)

    def test_external_names_across_lines_and_empty_literals(self):
        src = deck("LAYERMAP\nCut\nFILL\nA\nCOMPONENTMASKSHIFT Bot\nCut Top")
        tree = parse(src, strict=True)
        op, = tree.statements[-1].body
        self.assertEqual(op.modifiers[1].output.value, "Cut")
        self.assertEqual([v.value for v in op.modifiers[-1].arguments], ["Bot", "Cut", "Top"])
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        for bad in ('LAYERMAP "" FILL A', 'LAYERMAP O FILL ""', 'COMPONENTMASKSHIFT out ""'):
            with self.assertRaises(ParseError):
                parse(deck(bad), strict=True)

    def test_repeated_prefix_settings_still_detect_later_conflict(self):
        rows = "LAYERMAP Bot NET:VIA_BOT A\nLAYERMAP Mid NET:VIA_CUT:013 A\nLAYERMAP Top NET:VIA_TOP A\nNETPROPERTYNAME n\n"
        stack = "VIASTACK Bot Mid Top VIAPREFIX "
        s = deck(rows + (stack+"Stable\n")*256 + stack+"Changed")
        ds = validate_svrf(s, strict=True, follow_includes=False).diagnostics
        self.assertEqual([(d.code, s[d.start_offset:d.end_offset]) for d in ds],
                         [("semantic.rdb.def_via_prefix", "Changed")])

    def test_recovery_at_branch_and_rule_comment_boundaries(self):
        broken = operation("LAYERMAP L NET:TYPO A")
        for body, label in (("#IFDEF Flag\n"+broken+"\n#ELSE\nCOPY A\n#ENDIF", "stop_preprocessor:#ELSE"),
                            ("#IFDEF Flag\n"+broken+"\n#ENDIF\nCOPY A", "stop_preprocessor:#ENDIF"),
                            (broken+"\n@ an unrelated note\nCOPY A", "rule_comment")):
            tree, ds = parse_with_diagnostics(DEFS+"R {\n"+body+"\n}")
            self.assertEqual(len(ds), 1)
            self.assertIn(" -> "+label+"]", ds[0].message)
            self.assertNotIn("unrelated note", ds[0].message)
            self.assertEqual(sum(isinstance(n, ast.ErrorNode) for n in tree.walk()), 1)
            self.assertEqual(sum(isinstance(n, ast.UnaryOp) and n.op == "COPY" for n in tree.walk()), 1)
