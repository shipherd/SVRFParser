"""Device selector roles and recovery at adjacent directives."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class DeviceLayerSelectorRolesAndRecovery(CrossParserChecks):
    def test_model_is_not_a_layer_or_directive(self):
        src = 'D=DEVICE LAYER M(\nLAYER\n) ANNOTATE LVS ANNOTATE DEVICES D'
        tree, _ = self.trees(src)
        assignment, link = tree.statements
        self.assertEqual(assignment.expression.modifiers, ["M(LAYER)", "ANNOTATE"])
        self.assertEqual(link.arguments[0].name, "D")
        self.check(src)

    def test_exclude_cell_is_independent(self):
        for tail in ("", " ANNOTATE", " EXCLUDE UNUSED", " PROPERTY"):
            for sep in (" ", "\n"):
                with self.subTest(tail=tail, sep=sep):
                    op = "DEVICE LAYER R" + tail
                    src = "D=" + op + sep + "EXCLUDE CELL Spare"
                    tree, _ = self.trees(src)
                    assignment, directive = tree.statements
                    self.assertEqual(assignment.expression.source_text, op)
                    self.assertEqual(directive.keywords, ["EXCLUDE", "CELL"])
                    self.check(src)

    def test_missing_selector_leaves_link_command(self):
        src = "D=DEVICE LAYER LVS PUSH DEVICES YES"
        self.check(src, "semantic.device_layer.missing_modifier", "DEVICE LAYER")
        tree, _ = self.trees(src)
        self.assertEqual(tree.statements[1].keywords, ["LVS", "PUSH", "DEVICES"])

    def test_bad_fields_keep_adjacent_directive(self):
        for bad, site in (
            ("D=DEVICE LAYER M(A) M(LAYER)", "M"),
            ("D=DEVICE LAYER TEMPLATE T TEMPLATE U", "TEMPLATE"),
            ("D=DEVICE LAYER M()", ")"),
            ("D=DEVICE LAYER M(", "LVS"),
            ("D=DEVICE LAYER TEMPLATE", "LVS"),
            ("D=DEVICE LAYER M EXCLUDE", "LVS"),
            ("D=DEVICE LAYER M ANNOTATE P ANNOTATE Q [PROPERTY K K=1]", "ANNOTATE"),
            ("LVS LARGE DEVICE LAYER 12", "12"),
            ("LVS ANNOTATE DEVICES X Extra", "Extra"),
            ("LVS ANNOTATE DEVICES", "LVS"),
            ("LVS PUSH DEVICES SEPARATE", "LVS"),
            ("LVS PUSH DEVICES NO LDE", "LDE"),
        ):
            with self.subTest(bad=bad):
                keep = "LVS PUSH DEVICES YES"
                src = bad + " " + keep
                self.check(src, "validation.parse_error", site)
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                error, directive = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, directive.source_text), (bad, keep))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
