import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class DfmOrEdgeContracts(CrossParserChecks):
    def test_qualified_layer_parts_keep_their_types_and_spelling(self):
        src = ('X = DFM OR EDGE 0 7::Both "Both"::9 Conflicts::\n"Mixed Part" '
               '"Conflicts" 1048575 BOTH\nAfter = COPY 2')
        tree, _ = self.trees(src)
        result, after = tree.statements
        op = result.expression
        low, first, second, third, quoted, high = op.operands
        self.assertEqual((low.value, high.value), (0, 1048575))
        self.assertIsInstance(quoted, ast.StringLiteral)
        self.assertEqual(quoted.value, "Conflicts")
        self.assertTrue(all(isinstance(x, ast.LayerRef) for x in (first, second, third)))
        self.assertEqual([x.name for x in (first, second, third)],
                         ["7::BOTH", "Both::9", "CONFLICTS::Mixed Part"])
        self.assertEqual(third.source_text, 'Conflicts::\n"Mixed Part"')
        self.assertEqual(([x.kind for x in op.modifiers], after.name), (["BOTH"], "AFTER"))

    def test_mixed_geometry_and_original_layer_limits(self):
        src = ('LAYER "Both" 1\nPolyA = COPY 2\nSideA = DFM OR EDGE 3\n'
               'FaultA = EXTERNAL 4 < 2\n'
               'X = DFM OR EDGE 0 "Both" PolyA SideA FaultA 1048575 CONFLICTS')
        self.check(src)

    def test_invalid_original_layers_and_empty_name(self):
        src = 'X = DFM OR EDGE 0 1048575 1048576 (-1) 0.125 (0 - 1) "" BOTH'
        self.trees(src)
        self.check_diagnostics(src, [
            ("semantic.dfm_or_edge." + kind, "error", src.index(site), src.index(site) + len(site))
            for kind, sites in (("layer_kind", ("1048576", "(-1)", "0.125", "(0 - 1)")),
                                ("layer_name", ('""',)))
            for site in sites
        ])

    def test_wrapped_selector_before_prefix_operation(self):
        for following in ("COPY 7", 'COPY "AND"', "DFM OR EDGE 7"):
            with self.subTest(following=following):
                src = "X = DFM OR EDGE 1 Both\n::Part\nCONFLICTS " + following
                tree, _ = self.trees(src)
                result, kept = tree.statements
                self.assertEqual(result.expression.operands[1].name, "BOTH::PART")
                self.assertEqual(result.expression.modifiers[0].kind, "CONFLICTS")
                self.assertEqual(kept.source_text, following)
                self.check("X = DFM OR EDGE 1 BOTH\nCONFLICTS " + following,
                           "validation.parse_error", "CONFLICTS")

    def test_incomplete_qualifier_preserves_next_statement(self):
        for tail, site in (("7 Both::", "::"), ("$Part:", ":"), ('"Part"::', "::")):
            for following in ("COPY 2", "LAYER Other 2", "LeftA AND 2", "DFM OR EDGE 3"):
                with self.subTest(tail=tail, following=following):
                    bad = "X = DFM OR EDGE " + tail
                    src = bad + "\n" + following
                    self.check(src, "validation.parse_error", site)
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        error, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad)+1, len(src)))

    def test_unfinished_layer_names(self):
        for tail, site in (("7 Part::", "::"), ('7 "Open', '"Open'), ('Both::"Open', '"Open')):
            with self.subTest(tail=tail):
                self.check("X = DFM OR EDGE " + tail, "validation.parse_error", site)
