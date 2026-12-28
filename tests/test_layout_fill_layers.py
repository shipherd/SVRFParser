"""Fill layer names, patterns, and recovery at the next statement."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


FILL = "LAYOUT FILL LAYER"
DUMMY = "LAYOUT DUMMY LAYER"
HEADS = (FILL, DUMMY)
ORIGINAL = "semantic.layout_fill_layers.original_layer"


class LayoutFillLayersTests(CrossParserChecks):
    def test_only_exact_heads_use_layer_fields(self):
        for head in HEADS:
            with self.subTest(head=head):
                src = head + "S TILES"
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords + node.arguments, src.split())
                self.check(src)

    def test_ordered_fields_and_spans(self):
        fields = (
            ("StripeA", ast.LayerRef("STRIPEA")),
            ('"Trim Blue"', ast.StringLiteral("Trim Blue")),
            ("layout::cap", ast.LayerRef("LAYOUT::CAP")),
            ('deck:"Outer Ring"', ast.LayerRef("DECK:Outer Ring")),
            ('"Rim*Top*"', ast.StringLiteral("Rim*Top*")),
            ('"*"', ast.StringLiteral("*")),
        )
        for head in HEADS:
            with self.subTest(head=head):
                src = "  " + head.lower().replace(" ", "\n ") + "\n  "
                src += " // wrap\n  ".join(raw for raw, _ in fields)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, len(src)))
                for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(expected))
                    self.assertEqual(arg.source_text, raw)
                    self.assertEqual(arg.start_offset, src.index(raw))

    def test_alias_repetition_and_forward_references(self):
        src = (f'{FILL} DotA DotA {DUMMY} "DotA" "Cut*"\n'
               f'{FILL} mask::insert "Buffer Rail" {DUMMY} "*"\n'
               'LAYER DotA 58\nLAYER mask::insert 59\nLAYER "Buffer Rail" 60')
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([(n.keywords, len(n.arguments)) for n in tree.statements[:4]],
                         [(FILL.split(), 2), (DUMMY.split(), 2), (FILL.split(), 2), (DUMMY.split(), 1)])

    def test_exact_names_must_resolve_to_original_layers(self):
        prefix = 'LAYER SourceA 26\nOutA = COPY SourceA\nVARIABLE HeightA 7\n'
        for head in HEADS:
            for field, code in (("OutA", ORIGINAL), ('"OutA"', ORIGINAL),
                                ("HeightA", "semantic.reference.undefined"),
                                ("upper::Lost", "semantic.reference.undefined"),
                                ('"Absent Sheet"', "semantic.reference.undefined"),
                                ('""', "semantic.directive.invalid_value"),
                                ('die::"Via*"', "semantic.directive.invalid_value")):
                with self.subTest(head=head, field=field):
                    src = prefix + head + ' SourceA "Out*"\n  ' + field
                    self.trees(src)
                    self.check(src, code, field)

    def test_branch_dependent_origin(self):
        for head in HEADS:
            with self.subTest(head=head):
                src = "#IFDEF USE_DRAWN\nLAYER MeshA 77\n#ELSE\nMeshA = COPY 2\n#ENDIF\n" + head + " MeshA"
                self.check(src, ORIGINAL, "MeshA", strict=False, severity="warning")
                self.check(src, ORIGINAL, "MeshA")

    def test_missing_or_complete_list_leaves_next_statement(self):
        for head in HEADS:
            self.check(head, "semantic.directive.missing_argument", head)
            for fields in ("", '\n "Stub*"'):
                command = head + fields
                for tail in (" QueueA = COPY 1", " deck::queue = COPY 2", '\n"Gate A" { COPY 3 }',
                             "\narea::check { COPY 4 }", " LAYER TrackA 6", "\nLAYOUT PRIMARY UpperA",
                             " 1 AND 2", "\n(3 OR 4) AND 5", "\n#IFDEF OPTION_A\nCOPY 7\n#ENDIF"):
                    with self.subTest(command=command, tail=tail):
                        src = command + tail
                        tree, _ = self.trees(src)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (command, tail.strip()))
                        self.check(src, None if fields else "semantic.directive.missing_argument", head)

    def test_bad_fields_do_not_swallow_definitions(self):
        for head in HEADS:
            for fields, site in (("17", "17"), ("LineA\n 9", "9"), ("-4", "-"),
                                 ("*BarA", "*"), ("BarA*", "*"), ("A*B", "*"),
                                 ("RowA, RowB", ","), ("(RowA)", "("), ("RowA + RowB", "+"),
                                 ("RowA [ optA = 1\n optB = 2 ]", "["), ("bank::", "::"),
                                 ('"Unclosed*', '"Unclosed*')):
                gap = "\n" if fields in ("bank::", '"Unclosed*') else " "
                for tail in ("keep::out = COPY 1", "audit::width { COPY 2 }"):
                    with self.subTest(head=head, fields=fields, tail=tail):
                        command = head + " " + fields
                        src = command + gap + tail
                        with self.assertRaises(ParseError):
                            parse(src, strict=True)
                        start = command.rindex(site)
                        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
                        tree = parse(src)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (command, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
