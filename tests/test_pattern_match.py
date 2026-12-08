import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter


OP = "DFM PATTERN MATCH"
SPEC = "DFM SPEC PATTERN MATCH LAYER_MAP"


class PatternMatchTests(unittest.TestCase):
    def checked(self, source):
        tree = parse(source, strict=True)
        self.assertTrue(tree.structurally_equal(parse(SvrfPrinter().emit(tree), strict=True)))
        return tree.statements

    def codes(self, source):
        return [d.code for d in validate_svrf(source, strict=True, follow_includes=False).diagnostics]

    def test_report_is_a_rule_statement_not_a_match_operand(self):
        for filename, value in (('"Report File.CSV"', "Report File.CSV"), ("MiXeD/out.CsV", "MiXeD/out.CsV"),
                                ("${OUT}/Mixed.Csv", "${OUT}/Mixed.Csv"), ('"FIXED_PROP_VALUES"', "FIXED_PROP_VALUES")):
            source = (f'LAYER Base:Count 1\nR {{\nDFM\n PATTERN MATCH\n REPORT\n Base:Count\n {filename}\n'
                      ' FIXED_PROP_VALUES\n}')
            report, = self.checked(source)[-1].body
            self.assertIsInstance(report, ast.Directive)
            self.assertEqual(report.keywords, [*OP.split(), "REPORT"])
            self.assertEqual(report.arguments, ["BASE:COUNT", value, "FIXED_PROP_VALUES"])
            self.assertEqual(report.source_text.splitlines()[-1].strip(), "FIXED_PROP_VALUES")
            self.assertEqual(self.codes(source), [])
        self.assertEqual(self.codes(f'DMACRO M Marker {{ {OP} REPORT Marker "out" }}'), [])
        self.assertEqual(self.codes(f'LAYER A 1\nR {{\n#IFDEF F\n{OP} REPORT A "out"\n#ENDIF\n}}'), [])

    def test_report_diagnostics_keep_the_next_statement(self):
        report = OP + " REPORT"
        self.assertEqual(self.codes(f'{report} Missing "out"'), ["semantic.dfm.report_scope"])
        self.assertEqual(self.codes(f'R {{ {report} Absent "out" }}'), ["semantic.dfm.unknown_count_layer"])
        self.assertEqual(self.codes(f'LAYER Count 1\nR {{ {report} Count "" }}'), ["semantic.directive.invalid_value"])
        self.assertEqual(self.codes(f'R {{ {report} "" "out" }}'), ["semantic.directive.invalid_value"])
        for tail in ("", " Count"):
            source = f"LAYER Count 1\nR {{ {report}{tail}\n COPY Count }}"
            partial, following = self.checked(source)[-1].body
            self.assertEqual((partial.arguments, following.op), (["COUNT"] if tail else [], "COPY"))
            self.assertEqual(self.codes(source), ["semantic.directive.missing_argument"])
        for args in ("FIXED_PROP_VALUES", "A FIXED_PROP_VALUES", 'A "out" FIXED_PROP_VALUES FIXED_PROP_VALUES'):
            source = f'R {{ {report} {args}\n NEXT = 1\n COPY NEXT }}'
            with self.assertRaises(ParseError):
                parse(source, strict=True)
            tree, diagnostics = parse_with_diagnostics(source)
            self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
            self.assertEqual(source[diagnostics[0].start_offset:diagnostics[0].end_offset], "FIXED_PROP_VALUES")
            self.assertEqual(tree.statements[0].body[1].name, "NEXT")
        source = f'LAYER A 1\nR {{ {report} A "out"\n FIXED_PROP_VALUES = A\n COPY FIXED_PROP_VALUES }}'
        self.assertEqual(self.checked(source)[-1].body[0].arguments, ["A", "out"])
        self.assertEqual(self.codes(source), [])

    def test_import_keeps_the_filename_or_embedded_name_literal(self):
        for kind, value, expected in (("PMDB", '"Some Library.pmdb"', "Some Library.pmdb"),
                                      ("PMDB", "${LIBROOT}/db/MiXeD.pmdb", "${LIBROOT}/db/MiXeD.pmdb"),
                                      ("EMBEDDED", "Library.v2", "Library.v2")):
            for policy in ("", "INVALID_PATTERNS WARNING", "INVALID_PATTERNS ERROR"):
                src = f"Source = DFM PATTERN IMPORT {kind}\n {value}\n{policy}\nX = {OP} UNMERGED Source BBOX_MARKER"
                imported, matched = self.checked(src)
                clauses = imported.expression.modifiers
                self.assertEqual((clauses[0].keywords, clauses[0].arguments[0].value), ([kind], expected))
                self.assertEqual([v.keywords for v in clauses[1:]], [policy.split()] if policy else [])
                self.assertEqual(matched.expression.operands[0].name, "SOURCE")
                self.assertEqual(self.codes(src), [])

    def test_optional_marker_parentheses_do_not_take_a_separate_expression(self):
        rule, = self.checked(f'R {{\nX = {OP} UNMERGED Lib BBOX_MARKER\n (A OR B) NET "Rail"\n}}')
        self.assertEqual((rule.body[0].expression.modifiers[0].arguments, rule.body[1].op), ([], "NET"))
        node, = self.checked(f'X = {OP} UNMERGED Lib BBOX_MARKER\n ("Layer")')
        self.assertEqual(node.expression.modifiers[0].arguments[0].value, "Layer")

    def test_marker_variants_and_source_spans(self):
        for marker, key, value in (('MARKER "Check Box"', "MARKER", "Check Box"), ("BBOX_MARKER", "BBOX_MARKER", None),
                                   ('BBOX_MARKER("Top")', "BBOX_MARKER", "Top"), ("MATCHED_MARKER(003)", "MATCHED_MARKER", "003"),
                                   ('DRAWN_MARKER ("Edge")', "DRAWN_MARKER", "Edge"),
                                   ('DONT_CARE_MARKER\n(\n "A"\n)', "DONT_CARE_MARKER", "A")):
            with self.subTest(marker=marker):
                source = f"X = {OP} UNMERGED (A OR B) {marker}\nY = B"
                first, following = self.checked(source)
                operation = first.expression
                self.assertEqual((operation.op, following.name), (OP, "Y"))
                self.assertEqual([(v.op, v.source_text) for v in operation.operands], [("OR", "(A OR B)")])
                clause, = operation.modifiers
                self.assertEqual((clause.keywords, clause.source_text), ([key], marker))
                self.assertEqual([a.value for a in clause.arguments], [] if value is None else [value])

    def test_marker_layout_matrix(self):
        markers = ((('MARKER', '"Case Name"'), 'Case Name'), (('BBOX_MARKER',), None),
                   (('BBOX_MARKER', '(', '008', ')'), '008'), (('MATCHED_MARKER', '(', '"Layer Name"', ')'), 'Layer Name'),
                   (('DRAWN_MARKER', '(', '7', ')'), '7'), (('DONT_CARE_MARKER', '(', '"A"', ')'), 'A'))
        clauses = ('LAYER_MAP_SPEC', 'Routes', 'TRAITS', '[', 'MATCH_ID', 'MATCH_ORIENT', ']',
                   'KEYS', '[', '"First"', '"Second"', ']', 'MAGNIFICATION', '2')
        for (marker, value), macro, sep, last, grouped in product(
                markers, (False, True), (' ', '\n', '\r\n // ordinary comment\r\n '), (False, True), (False, True)):
            with self.subTest(marker=marker, macro=macro, sep=sep, last=last, grouped=grouped):
                lib = 'CMACRO Parts Lib' if macro else 'Lib'
                options = clauses + marker if last else marker + clauses
                expr = sep.join(('DFM', 'PATTERN', 'MATCH', 'UNMERGED', lib, *options))
                if grouped:
                    expr = '(' + expr + ')'
                rule = self.checked('DMACRO Parts P { P }\nR {\n X = ' + expr + '\n NEXT = Lib\n}')[-1]
                selected, following = rule.body
                library, = selected.expression.operands
                self.assertIsInstance(library, ast.MacroCall if macro else ast.LayerRef)
                self.assertEqual((library.name, following.name), ('PARTS' if macro else 'LIB', 'NEXT'))
                clause = selected.expression.modifiers[-1 if last else 0]
                self.assertEqual((clause.keywords, [arg.value for arg in clause.arguments]),
                                 ([marker[0]], [] if value is None else [value]))

    def test_option_lists_and_scalar_have_separate_roles(self):
        source = ('LAYER Lib 1\nVARIABLE Scale 2\n'
                  f'{SPEC} Routes MAP [ 3 (2) ]\nX = {OP} UNMERGED Lib\n LAYER_MAP_SPEC Routes\n'
                  'MARKER "Custom" EXCLUDE_PATTERN_LAYERS [ 001 "Library Name" ]\n'
                  'PROPERTIES ["Label" "Other"] TRAITS [MATCH_TYPE MATCH_ID MATCH_ORIENT]\n'
                  'KEYS ["Class A"] MAG Scale*2')
        op = self.checked(source)[-1].expression
        self.assertEqual([v.keywords for v in op.modifiers], [[k] for k in (
            "LAYER_MAP_SPEC", "MARKER", "EXCLUDE_PATTERN_LAYERS", "PROPERTIES", "TRAITS", "KEYS", "MAGNIFICATION")])
        self.assertEqual([n.value for n in op.modifiers[2].arguments[0].items], ["001", "Library Name"])
        self.assertEqual([n.text for n in op.modifiers[4].arguments[0].items], ["MATCH_TYPE", "MATCH_ID", "MATCH_ORIENT"])
        self.assertEqual(op.modifiers[-1].arguments[0].op, "*")
        self.assertEqual(self.codes(source), [])
        for choice in ("NONE", "ALL"):
            self.assertEqual(self.checked(f"X = {OP} UNMERGED A PROPERTIES {choice} BBOX_MARKER")[0]
                             .expression.modifiers[0].keywords, ["PROPERTIES", choice])

    def test_layer_map_entries_are_typed_and_keep_implicit_bindings(self):
        head = "DFM\n SPEC\n PATTERN MATCH\n LAYER_MAP"
        source = (f'LAYER Source 1\nLAYER Implicit 3\n{head} Routes\n MAP\n[ 007 (Source) '
                  '"MiXeD" ("Source") "Skip" (2) "Implicit" ]\nAFTER = Source')
        spec = self.checked(source)[-2]
        self.assertEqual((spec.kind, spec.variant, spec.name), ("PATTERN MATCH", "LAYER_MAP", "ROUTES"))
        clause, = spec.body
        self.assertEqual(clause.keywords, ["MAP"])
        rows = clause.arguments[0].items
        self.assertTrue(all(isinstance(row, ast.PatternMapEntry) for row in rows))
        self.assertEqual([r.pattern.value for r in rows], ["007", "MiXeD", "Skip", "Implicit"])
        self.assertEqual([r.source_text for r in rows], ['007 (Source)', '"MiXeD" ("Source")', '"Skip" (2)', '"Implicit"'])
        self.assertEqual((rows[0].layout.name, rows[1].layout.value, rows[2].layout.value, rows[3].layout),
                         ("SOURCE", "Source", 2, None))
        self.assertEqual(self.codes(source), [])

    def test_map_names_are_not_layout_layers_and_can_be_forward_or_conditional(self):
        decl = f'{SPEC} Routes MAP [ 1 ]'
        use = f"X = {OP} UNMERGED A BBOX_MARKER LAYER_MAP_SPEC Routes"
        self.assertEqual(self.codes("LAYER A 1\n" + use + "\n" + decl), [])
        self.assertEqual(self.codes("LAYER A 1\nLAYER Routes 2\n" + use), ["semantic.dfm.unknown_pattern_map"])
        self.assertEqual(self.codes(decl + "\nX = COPY Routes"), ["semantic.reference.undefined"])
        self.assertEqual(self.codes(decl + "\n" + decl), ["semantic.duplicate_pattern_map"])
        self.assertEqual(self.codes("LAYER A 1\n#IFDEF F\n" + decl + "\n#ENDIF\n" + use), ["semantic.reference.conditional"])
        self.assertEqual(self.codes(f'{SPEC} M MAP ["Implicit" "External" (Missing)]'),
                         ["semantic.dfm.unknown_layout_layer"] * 2)
        self.assertEqual(self.codes(f"LAYER A 1\nX = {OP} UNMERGED A BBOX_MARKER MAGNIFICATION -0.5"),
                         ["semantic.drc.geometry_value"])
        self.assertEqual(self.codes(f"LAYER A 1\nX = {OP} UNMERGED A BBOX_MARKER MAG UnboundScale"),
                         ["semantic.reference.scalar_undefined"])

    def test_macro_splices_and_following_statement_are_not_options(self):
        source = ('LAYER A 1\nDMACRO Parts Lib Routes { Lib LAYER_MAP_SPEC Routes\n PROPERTIES ALL\n TRAITS [MATCH_ID] }\n'
                  f'{SPEC} MapName MAP [1]\nR {{\n X = {OP} UNMERGED CMACRO Parts A MapName\n'
                  ' MATCHED_MARKER("Foo")\n MARKER = A\n COPY MARKER\n}')
        _, macro, _, rule = self.checked(source)
        self.assertEqual([c.keywords for c in macro.body[1:]], [["LAYER_MAP_SPEC"], ["PROPERTIES", "ALL"], ["TRAITS"]])
        assignment, other, copy = rule.body
        call, = assignment.expression.operands
        self.assertEqual((call.name, [v.name for v in call.arguments], other.name, copy.op),
                         ("PARTS", ["A", "MAPNAME"], "MARKER", "COPY"))
        self.assertEqual(self.codes(source), [])
        call = self.checked(f"X = {OP} UNMERGED CMACRO Unknown B DRAWN_MARKER(3)")[0].expression.operands[0]
        self.assertEqual([v.name for v in call.arguments], ["B"])
        macro, = self.checked("DMACRO M { KEYS AND B\n MAG\n NEXT = 1 }")
        self.assertEqual((macro.body[0].op, macro.body[1].name), ("AND", "MAG"))

    def test_invalid_patterns_do_not_swallow_following_definition(self):
        invalid = [f"X = {OP} " + tail for tail in (
            "A B", "UNMERGED", "UNMERGED A", "UNMERGED A MARKER unquoted", "UNMERGED A DRAWN_MARKER()",
            "UNMERGED A MATCHED_MARKER(bare)", "UNMERGED A MATCHED_MARKER(3", "UNMERGED A DONT_CARE_MARKER",
            "UNMERGED A BBOX_MARKER()", 'UNMERGED A BBOX_MARKER KEYS [bare]', 'UNMERGED A BBOX_MARKER KEYS ["ok"',
            "UNMERGED A BBOX_MARKER TRAITS [OTHER]", "UNMERGED A BBOX_MARKER PROPERTIES []",
            "UNMERGED A BBOX_MARKER BBOX_MARKER", "UNMERGED A BBOX_MARKER MAG")]
        invalid += [f"{SPEC} M " + tail for tail in ("", "MAP []", "MAP [", "MAP [bare]", "MAP [1 (2]", 'MAP ["one" (A)')]
        invalid += ["X = DFM PATTERN IMPORT " + tail for tail in (
            "", "PMDB", 'EMBEDDED ""', 'PMDB "a" INVALID_PATTERNS BAD',
            'EMBEDDED "embedded" INVALID_PATTERNS ERROR INVALID_PATTERNS WARNING')]
        for text in invalid:
            with self.subTest(text=text):
                source = text + "\nNEXT = A"
                with self.assertRaises(ParseError):
                    parse(source, strict=True)
                tree, ds = parse_with_diagnostics(source)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "NEXT")
