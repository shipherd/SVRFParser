"""Probe selectors, explicit PEX pad layers and external probe/pad mappings."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.perc_ldl_pads import fields
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


DISTRIBUTE = "PERC LDL DISTRIBUTE PROBE"
PEX = "PERC LDL PEX PAD LAYER"
PAIR = "PERC LDL PROBE PAD LAYERS"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
UNKNOWN = "semantic.reference.undefined"


class PercLdlPadTests(CrossParserChecks):
    def test_distribute_selector_and_layer_names(self):
        first = "pErC LDL\n distribute /* wrap */ Probe // selector\r\n  aLl"
        src = (first + f' {DISTRIBUTE} "All" {DISTRIBUTE} all::Wire\n'
               'LAYER "All" 8\nLAYER all::Wire 9')
        tree, _ = self.trees(src)
        self.check(src)
        selector, quoted, qualified = tree.statements[:3]
        self.assertEqual((selector.keywords, selector.source_text), (DISTRIBUTE.split(), first))
        option, = selector.arguments
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.arguments, option.source_text), ("ALL", [], "aLl"))
        self.assertEqual((option.start_offset, option.end_offset), (len(first)-3, len(first)))
        self.assertEqual(list(fields(selector)), [("literal", option)])
        for node, raw, expected in ((quoted, '"All"', ast.StringLiteral("All")),
                                    (qualified, "all::Wire", ast.LayerRef("ALL::WIRE"))):
            arg, = node.arguments
            self.assertTrue(arg.structurally_equal(expected))
            self.assertEqual(list(fields(node)), [("layer", arg)])
            self.assertEqual(SvrfPrinter().emit(node), DISTRIBUTE + " " + raw)

    def test_pex_patterns_and_exact_original_or_derived_layers(self):
        values = [("rOuTe", ast.LayerRef("ROUTE")), ("padCopy", ast.LayerRef("PADCOPY")),
                  ('"dark Teal"', ast.StringLiteral("dark Teal")), ("layer::Tile:7", ast.LayerRef("LAYER::TILE:7")),
                  ('"Mask*"', ast.StringLiteral("Mask*")), ('"Cap?Top"', ast.StringLiteral("Cap?Top"))]
        row = "Perc ldl pEx\n pad Layer " + " // more\n ".join(raw for raw, _ in values)
        src = row + '\nLAYER Route 4\nPadCopy = COPY Route\nLAYER "dark Teal" 7\nLAYER layer::Tile:7 8'
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[0]
        self.assertEqual((node.keywords, node.source_text), (PEX.split(), row))
        contexts = annotate_expression_contexts(tree)
        for arg, (raw, expected) in zip(node.arguments, values, strict=True):
            self.assertTrue(arg.structurally_equal(expected))
            self.assertEqual((arg.start_offset, arg.end_offset), (row.index(raw), row.index(raw)+len(raw)))
            self.assertEqual(arg.source_text, raw)
            role = "literal" if "*" in raw or "?" in raw else "layer"
            self.assertEqual(contexts.semantic_context_for(arg), role)
        self.assertEqual(SvrfPrinter().emit(node), PEX + " " + " ".join(raw for raw, _ in values))

    def test_repeated_external_mappings_preserve_order(self):
        rows = [PAIR + ' wire::"Layer 1" PadQ', PAIR + ' UpperA\n "Upper Pad"']
        src = " ".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        contexts = annotate_expression_contexts(tree)
        expected = [(ast.LayerRef("WIRE::Layer 1"), ast.LayerRef("PADQ")),
                    (ast.LayerRef("UPPERA"), ast.StringLiteral("Upper Pad"))]
        for node, row, pair in zip(tree.statements, rows, expected, strict=True):
            self.assertEqual((node.keywords, node.source_text), (PAIR.split(), row))
            self.assertEqual(SvrfPrinter().emit(node), row.replace("\n", ""))
            for arg, want in zip(node.arguments, pair, strict=True):
                self.assertTrue(arg.structurally_equal(want))
                self.assertEqual(contexts.semantic_context_for(arg), "layer")

    def test_layer_scope_and_invalid_patterns(self):
        for command in (DISTRIBUTE, PEX):
            for name in ('"Lost Wire"', "all::Unknown"):
                src = command + " " + name
                self.check(src, UNKNOWN, name)
                self.check(src, UNKNOWN, name, strict=False, severity="warning")
            self.check("#IFDEF Mode\nLAYER TraceA 4\n#ENDIF\n" + command + " TraceA",
                       "semantic.reference.conditional", "TraceA")
        self.check(f'DMACRO Pads X Y {{\n{DISTRIBUTE} X\n{PEX} X Y "Stub?*"\n}}')
        for prefix, value in ((DISTRIBUTE, '""'), (DISTRIBUTE, '"Bad*"'), (PAIR + " TopA", '""'),
                              (PAIR + " TopA", '"Bad?"'), (PEX, '""'), (PEX, 'die::"Bad*"')):
            with self.subTest(prefix=prefix, value=value):
                self.check(prefix + " " + value, INVALID, value)

    def test_adjacent_statements_and_missing_operands(self):
        for row, count, complete in ((DISTRIBUTE, 0, False), (DISTRIBUTE + " ALL", 1, True),
                                     (PEX, 0, False), (PEX + " Wire", 1, True), (PAIR, 0, False),
                                     (PAIR + " Wire", 1, False), (PAIR + " Wire PadA", 2, True)):
            for tail in (" All::Next = COPY Wire", '\n"Pad" { COPY Wire }', " COPY Wire", " Wire AND Wire",
                         "\n(Wire OR Wire) AND Wire", " LAYER Keep 9", ' PERC LDL PROBE PATH "Logs/Case.txt"'):
                with self.subTest(row=row, tail=tail):
                    src = "LAYER Wire 3\n" + row + tail
                    tree, _ = self.trees(src)
                    self.check(src, None if complete else MISSING, row)
                    _, node, kept = tree.statements
                    self.assertEqual((node.source_text, len(node.arguments), kept.source_text), (row, count, tail.strip()))
        for row in (DISTRIBUTE + " ALL", PEX + " X Y", PAIR + " X Y"):
            tree, _ = self.trees(row + " AND A B")
            self.assertEqual([n.source_text for n in tree.statements], [row, "AND A B"])

    def test_exact_heads_only(self):
        for row in (DISTRIBUTE + "S ALL", PEX + "S PadA", PAIR[:-1] + " TopA PadA"):
            tree, _ = self.trees(row)
            node, = tree.statements
            self.assertEqual(node.keywords + node.arguments, row.upper().split())

    def assert_recovery(self, row, token, tail):
        src = row + tail
        start = src.index(token, len("PERC LDL "))
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(token))])
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", start, start+len(token))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in native["statements"]],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(src)-len(tail.strip()), len(src)))])

    def test_bad_fields_and_partial_heads_keep_next_statement(self):
        for row, token in ((DISTRIBUTE + " ALL Extra::Layer", "Extra"), (DISTRIBUTE + " First ALL", "ALL"),
                           (DISTRIBUTE + " 8", "8"), (PAIR + " A B\n Extra", "Extra"), (PAIR + " A, B", ","),
                           (PEX + " (Route)", "("), (PEX + " Side [x = 3\n y = 5]", "["),
                           (PEX + " Pat*", "*"), (PEX + " Pat?", "Pat?"), (PEX + " ?Pad", "?")):
            for tail in (" Next = COPY Wire", "\nCheckA { COPY Wire }", " LAYER Keep 4"):
                with self.subTest(row=row, tail=tail):
                    self.assert_recovery(row, token, tail)
        self.assert_recovery(PEX + " Bad::", "::", "\nNext = COPY Wire")
        self.assert_recovery(PEX + ' "Broken*', '"Broken*', "\nNext = COPY Wire")
        self.assert_recovery("PERC LDL DISTRIBUTE", "PROBE", " PROBE::Next = COPY Wire")
        self.assert_recovery("PERC LDL PEX PAD", "LAYER", " LAYER = COPY Wire")
        self.assert_recovery("PERC LDL PROBE PAD", "LAYERS", " LAYERS { COPY Wire }")
