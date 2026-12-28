"""Black-box layer roles, high-short policies and statement boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BLACK = "LVS BLACK BOX PORT"
PRESERVE = "LVS PRESERVE BOX PORTS"
LAYERS = "LAYER PadA 1\nLAYER MarkA 2\nLAYER TrackA 3\nTEXT LAYER MarkA\nCONNECT TrackA\n"
PORT = BLACK + " PadA MarkA TrackA"
PARSE = "validation.parse_error"
MISSING = "semantic.directive.missing_argument"


class LvsBoxPortsTests(CrossParserChecks):
    def test_ordered_qualified_layers(self):
        fields = [('lvs::"Pad A"', ast.LayerRef("LVS::Pad A")), ("Tech:TagA", ast.LayerRef("TECH:TAGA")),
                  ('"Track A"', ast.StringLiteral("Track A"))]
        for gap in (" ", " // wrap\r\n  ", " /* split\n */ "):
            with self.subTest(gap=gap):
                row = gap.join([*BLACK.lower().split(), *(raw for raw, _ in fields)])
                src = "  " + row + "\nLAYER Next 4"
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text, following.name), (BLACK.split(), row, "NEXT"))
                self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(row)))
                roles = annotate_expression_contexts(tree)
                for layer, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(expected.structurally_equal(layer))
                    self.assertEqual(layer.source_text, raw)
                    self.assertEqual((layer.start_offset, layer.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                    self.assertEqual(roles.semantic_context_for(layer), "layer")

    def test_preserve_forms_and_phrase_spans(self):
        for tail in (("nO",), ("yEs",), ("Yes", "transform", "aLsO")):
            for gap in (" ", " // next\r\n ", "/* gap */"):
                with self.subTest(tail=tail, gap=gap):
                    row = gap.join((*PRESERVE.lower().split(), *tail))
                    tree, _ = self.trees(row)
                    self.check(row)
                    node, = tree.statements
                    self.assertEqual((node.keywords, node.source_text), (PRESERVE.split(), row))
                    parts = [tail[0]] + ([gap.join(tail[1:])] if len(tail) > 1 else [])
                    for option, raw in zip(node.arguments, parts, strict=True):
                        self.assertIsInstance(option, ast.GeometryOption)
                        kind = "TRANSFORM ALSO" if raw != tail[0] else tail[0].upper()
                        self.assertEqual((option.kind, option.arguments, option.source_text), (kind, [], raw))
                        start = row.index(raw)
                        self.assertEqual((option.start_offset, option.end_offset), (start, start+len(raw)))

    def test_depth_is_a_distinct_longer_head(self):
        src = LAYERS + BLACK + "\nDEPTH 4\n" + PORT + "\n" + BLACK + " DEPTH ALL"
        tree, _ = self.trees(src)
        self.check(src)
        numeric, port, all_depth = tree.statements[-3:]
        self.assertEqual(numeric.keywords, BLACK.split() + ["DEPTH"])
        self.assertEqual(numeric.arguments[0].value, 4)
        self.assertEqual(port.keywords, BLACK.split())
        self.assertEqual(all_depth.keywords, BLACK.split() + ["DEPTH", "ALL"])

    def test_repeated_ports_original_sets_and_derived_layers(self):
        src = (LAYERS + "LAYER MarkSet 7 8\nTEXT LAYER MarkSet\n"
               "PadCopy = COPY PadA\nRouteB = PadA OR TrackA\nCONNECT RouteB\n"
               + PORT + "\n" + PORT + "\n" + BLACK + ' PadCopy "MarkSet" RouteB\n'
               + BLACK + ' "PadA" "MarkA" "TrackA"\n' + BLACK + " 0 MarkA 3")
        tree, _ = self.trees(src)
        self.check(src)
        self.assertTrue(all(node.keywords == BLACK.split() for node in tree.statements[-5:]))
        port, text, wire = tree.statements[-1].arguments
        self.assertIsInstance(port, ast.NumberLiteral)
        self.assertIsInstance(text, ast.LayerRef)
        self.assertIsInstance(wire, ast.NumberLiteral)
        self.assertEqual((port.value, text.name, wire.value), (0, "MARKA", 3))

    def test_layer_diagnostics(self):
        for fields, code, site in (
            ('"" MarkA TrackA', "semantic.lvs_box.name", '""'),
            ('PadA "" TrackA', "semantic.lvs_box.name", '""'),
            ('PadA MarkA ""', "semantic.lvs_box.name", '""'),
            ("-1 MarkA TrackA", "semantic.lvs_box.layer_number", "-1"),
            ("PadA MarkA 1048576", "semantic.lvs_box.layer_number", "1048576"),
            ("0.5 MarkA TrackA", "semantic.lvs_box.layer_number", "0.5"),
            ("UnknownPad MarkA TrackA", "semantic.reference.undefined", "UnknownPad"),
            ('PadA "Unknown Tag" TrackA', "semantic.reference.undefined", '"Unknown Tag"'),
        ):
            with self.subTest(fields=fields):
                src = LAYERS + BLACK + " " + fields
                self.trees(src)
                self.check(src, code, site)

    def test_text_must_be_original_and_other_layers_polygonal(self):
        for text in ("CopyA", '"CopyA"'):
            self.check(LAYERS + "CopyA = COPY MarkA\n" + BLACK + " PadA " + text + " TrackA",
                       "semantic.lvs_box.original_layer", text)
        for expr in ("ANGLE PadA == 45", "INTERNAL PadA < 1"):
            with self.subTest(expr=expr):
                prefix = LAYERS + "ResultA = " + expr + "\nCONNECT ResultA\n" + BLACK
                self.check(prefix + " ResultA MarkA TrackA", "semantic.lvs_box.polygon", "ResultA")
                self.check(prefix + ' PadA MarkA "ResultA"', "semantic.lvs_box.polygon", '"ResultA"')
        src = LAYERS + "#IFDEF PICK\nMixedA = COPY MarkA\n#ELSE\nLAYER MixedA 12\n#ENDIF\n"
        self.check(src + BLACK + " PadA MixedA TrackA", "semantic.lvs_box.original_layer", "MixedA",
                   strict=False, severity="warning")

    def test_only_interconnect_requires_connectivity(self):
        row = BLACK + " TrackA MarkA PadA"
        self.check(LAYERS + row, "semantic.lvs_box.not_connected", "PadA")
        self.check(LAYERS + row + "\nSCONNECT TrackA PadA")
        self.check(LAYERS + row + "\nLAYER AliasA PadA\nCONNECT AliasA")
        self.check(LAYERS + row + "\nCONNECT 1")
        self.check(LAYERS + 'LAYER "3" 9\n' + BLACK + ' PadA MarkA "3"', "semantic.lvs_box.not_connected", '"3"')
        self.check(LAYERS + "#IFDEF F\nCONNECT PadA\n#ENDIF\n" + row,
                   "semantic.lvs_box.conditional", "PadA", strict=False, severity="warning")
        self.check(LAYERS + "#IFDEF F\nCONNECT PadA\n" + row + "\n#ENDIF")

    def test_shared_map_target_requires_both_kinds(self):
        base = LAYERS + "LAYER LabelAlias MarkA\n"
        geometry = "LAYER MAP 71 DATATYPE >= 0 2\n"
        text = "LAYER MAP 72 TEXTTYPE 5 2 8\n"
        row = BLACK + ' LabelAlias "markA" TrackA'
        code = "semantic.lvs_box.shared_map"
        for maps in ("", geometry + text, "#IFDEF F\n" + geometry + text + "#ENDIF\n"):
            self.check(base + maps + row)
            self.trees(base + maps + row)
        self.check(base + geometry + row, code, '"markA"')
        self.check(base + text + row, code, "LabelAlias")
        self.check(base + geometry + "LAYER MAP 72 TEXTTYPE 5 8\n" + BLACK + " 2 MarkA TrackA",
                   code, "MarkA")
        self.check(base + geometry + PORT)
        self.check(base + geometry + "#IFDEF F\n" + text + "#ENDIF\n" + row,
                   code, '"markA"', strict=False, severity="warning")
        self.check(base + geometry + "#IFDEF F\n" + text + row + "\n#ENDIF")
        self.check(base + geometry + text + BLACK + " MarkA MarkA MarkA",
                   "semantic.lvs_box.not_connected", "MarkA")

    def test_preservation_once_per_active_configuration(self):
        yes, no = PRESERVE + " YES TRANSFORM ALSO", PRESERVE + " NO"
        code = "semantic.lvs_box.duplicate_preserve_ports"
        self.check(yes + "\n" + yes, code, yes)
        self.check(yes + "\n" + no, code, no, strict=False)
        branches = "#IFDEF F\n" + yes + "\n#ELSE\n" + no + "\n#ENDIF"
        self.trees(branches)
        self.check(branches)
        self.check(branches + "\n" + yes, code, yes, strict=False)
        self.check("#IFDEF F\n" + no + "\n#ENDIF\n" + yes, code, yes, strict=False, severity="warning")

    def test_adjacent_statements(self):
        for row in (PORT, PRESERVE + " YES"):
            for tail in ("TRANSFORM = COPY PadA", "YES { COPY PadA }", '"ALSO" { COPY PadA }',
                         "TRANSFORM::Field = COPY PadA", "PadA AND TrackA", "LAYER Next 9", "COPY TrackA"):
                for gap in (" ", " // stop\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = LAYERS + row + gap + tail
                        tree, _ = self.trees(src)
                        node, following = tree.statements[-2:]
                        self.assertEqual((node.source_text, following.source_text), (row, tail))
                        self.assertEqual(following.start_offset, len(LAYERS + row + gap))
                        self.check(src)

    def test_short_port_keeps_missing_argument_code(self):
        for tail in ("", " PadA", " PadA\nMarkA"):
            row = BLACK + tail
            for following in ("", " Next = COPY PadA", "\nNext { COPY PadA }", "\nPadA AND TrackA", " LAYER Next 9"):
                with self.subTest(tail=tail, following=following):
                    src = LAYERS + row + following
                    self.check(src, MISSING, row)
                    self.check(src, MISSING, row, strict=False)
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[5].source_text, row)
                    if following:
                        self.assertEqual(tree.statements[6].source_text, following.strip())

    def test_invalid_inputs(self):
        for row, site in (
            (PRESERVE, ""), (PRESERVE + ' "YES"', '"YES"'), (PRESERVE + " 1", "1"),
            (PRESERVE + " YES TRANSFORM", ""), (PRESERVE + " NO TRANSFORM ALSO", "TRANSFORM"),
            (PRESERVE + " YES ALSO", "ALSO"), (PRESERVE + " YES\nNO", "NO"),
            (PRESERVE + " YES TRANSFORM SOURCE", "SOURCE"), (PRESERVE + " YES TRANSFORM ALSO ALSO", "ALSO"),
            (PRESERVE + " YES TRANSFORM ALSO\nTRANSFORM ALSO", "TRANSFORM"),
            (PRESERVE + " YES Extra", "Extra"), (PRESERVE + " NO\n42", "42"),
            (BLACK + " A 2 B", "2"), (BLACK + " A, B C", ","), (BLACK + " A B (C)", "("),
            (PORT + " Extra", "Extra"), (PORT + '\n"Extra"', '"Extra"'), (PORT + " 4", "4"),
        ):
            with self.subTest(row=row):
                self.check(row, PARSE, site)
                with self.assertRaises(ParseError):
                    parse(row, strict=True)

    def test_recovery_owns_bad_field_not_next_statement(self):
        for bad, site, tail in (
            (PRESERVE, "YES", "YES = COPY PadA"),
            (PRESERVE + " YES TRANSFORM", "ALSO", "ALSO { COPY PadA }"),
            (PRESERVE + " NO\nTRANSFORM\nALSO", "TRANSFORM", "LAYER Next 7"),
            (PRESERVE + " NO\nYES\nTRANSFORM\nALSO", "YES", "Next { COPY PadA }"),
            (PRESERVE + " YES YES", "YES", "Next = COPY PadA"),
            (PORT + " [ Bad = 1 ]", "[", "Next = COPY PadA"),
            (BLACK + " PadA 9\nTrackA", "9", "LAYER Next 7"),
            (PORT + "\nExtra", "Extra", "PadA AND TrackA"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap, tail=tail):
                    self.check_recovery(bad, site, tail, gap)
        self.check_recovery(BLACK + " PadA Bad::", "::", "Next { COPY PadA }", "\n")

    def check_recovery(self, bad, site, tail, gap):
        src = LAYERS + bad + gap + tail
        self.check(src, PARSE, site)
        tree, diagnostics = parse_with_diagnostics(src)
        error, kept = tree.statements[5:]
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        diagnostic, = diagnostics
        self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                         ("parser.parse_error", src.rindex(site), src.rindex(site)+len(site)))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"][5:]],
                             [("ErrorNode", (len(LAYERS), len(LAYERS+bad))),
                              (type(kept).__name__, (len(LAYERS+bad+gap), len(src)))])
