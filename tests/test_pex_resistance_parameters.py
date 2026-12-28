"""Resistance parameter fields, reference roles and recovery boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX RESISTANCE PARAMETERS"
LAYERS = "LAYER Rail 31\nLAYER Post 32\n"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
SYNTAX = "validation.parse_error"


class PexResistanceParametersTests(CrossParserChecks):
    def test_base_fields(self):
        src = (LAYERS + HEAD.lower() + " Rail\nTc1 -3e-4 TC2 +.75\nMaxLength 16.5 MAXRATIO 1.125\n"
               "BulkResistance 0 BULKMINWIDTH .02 ALLANGLE\nslotted")
        self.check(src)
        tree, _ = self.trees(src)
        node = tree.statements[-1]
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset), (len(LAYERS), len(src)))
        layer, *options = node.arguments
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("RAIL", "Rail"))
        self.assertEqual([a.kind for a in options],
                         ["TC1", "TC2", "MAXLENGTH", "MAXRATIO", "BULKRESISTANCE", "BULKMINWIDTH",
                          "ALLANGLE", "SLOTTED"])
        for opt, raw in zip(options[:-2], ("-3e-4", "+.75", "16.5", "1.125", "0", ".02"), strict=True):
            self.assertIsInstance(opt, ast.GeometryOption)
            value, = opt.arguments
            self.assertEqual(value.source_text, raw)
            self.assertEqual((opt.source_text.upper(), opt.end_offset), (opt.kind + " " + raw.upper(), value.end_offset))
        for flag in options[-2:]:
            self.assertEqual((flag.source_text.upper(), flag.arguments), (flag.kind, []))
        for body in ("Rail", "Rail Post", "Rail MaxRatio 1", "Rail Post MaxLength 0 MAXAREA 0"):
            self.trees(HEAD + " " + body)
            self.check(LAYERS + HEAD + " " + body)

    def test_rsh_wrapped_fields_and_qualified_names(self):
        for gap in (" ", " // next\r\n  "):
            src = gap.join(["pex", "Resistance", "PARAMETERS", 'Rsh::"Left Side"', "layer:Post",
                            "rSh", "TC1::value", "MaxLength", "7.25", "MAXAREA", ".013"])
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
            a, b, sheet, length, area = node.arguments
            self.assertEqual((a.name, b.name), ("RSH::Left Side", "LAYER:POST"))
            self.assertEqual((a.source_text, b.source_text), ('Rsh::"Left Side"', "layer:Post"))
            for option, key, raw in ((sheet, "rSh", "TC1::value"), (length, "MaxLength", "7.25"),
                                     (area, "MAXAREA", ".013")):
                self.assertEqual((option.kind, option.source_text), (key.upper(), key + gap + raw))
                child, = option.arguments
                self.assertEqual(child.source_text, raw)
            self.assertEqual(sheet.arguments[0].name, "TC1::VALUE")
            self.assertEqual((length.arguments[0].value, area.arguments[0].value), (7.25, .013))

    def test_qualified_expression_continuation(self):
        src = HEAD + ' Rail TC1 gain::"Low Range"\n* 2 TC2 (gain::"High Range" + 3)'
        tree, _ = self.trees(src)
        _, first, second = tree.statements[0].arguments
        self.assertEqual(first.arguments[0].left.name, "GAIN::Low Range")
        self.assertEqual(second.arguments[0].left.name, "GAIN::High Range")

    def test_trim_modes(self):
        prefix = 'LAYER "TRIM_VIAS" 51\nLAYER "Outer Rail" 52\n'
        for mode in ("yes", "NO", "Merge"):
            src = prefix + HEAD + ' "TRIM_VIAS" "Outer Rail"\ntrim_vias\n' + mode
            self.check(src)
            tree, _ = self.trees(src)
            a, b, trim = tree.statements[-1].arguments
            self.assertEqual((a.value, b.value), ("TRIM_VIAS", "Outer Rail"))
            self.assertEqual((trim.kind, trim.source_text), ("TRIM_VIAS", "trim_vias\n" + mode))
            choice, = trim.arguments
            self.assertEqual((choice.kind, choice.source_text, choice.arguments), (mode.upper(), mode, []))

    def test_scalar_and_layer_references(self):
        prefix = LAYERS + "VARIABLE Rsh::limit 4\nVARIABLE adjustment -2\n"
        src = prefix + HEAD + " Rail Post RSH Rsh::limit / 8 MAXLENGTH (adjustment + 2)\nMAXAREA 4 * Rsh::limit"
        self.check(src)
        tree, _ = self.trees(src)
        for opt in tree.statements[-1].arguments[2:]:
            self.assertIsInstance(opt.arguments[0], ast.BinaryOp)
        self.check(prefix + HEAD + " Rail TC1 adjustment TC2 -3")
        self.check(prefix + HEAD + " Rail TC1 drift", "semantic.reference.scalar_undefined", "drift")
        self.check(prefix + HEAD + " Rail MAXLENGTH cap\nVARIABLE CAP 9", "semantic.variable.before_definition", "cap")
        self.check(prefix + HEAD + " Rail TC2 2 / 0", "semantic.numeric.domain", "2 / 0")
        self.check(prefix + HEAD + ' Rail "Missing" TRIM_VIAS YES', "semantic.reference.undefined", '"Missing"')
        self.check(prefix + HEAD + ' "" ALLANGLE', INVALID, '""')
        self.check(prefix + "Sides = INSIDE EDGE Rail Post\n" + HEAD + " Sides TC2 1", "semantic.pex.polygon", "Sides")
        self.check(prefix + "Dup = COPY Rail\n" + HEAD + " Dup TC2 1")

    def test_domains_and_layer_counts(self):
        prefix = LAYERS + "VARIABLE deficit -4\n" + HEAD + " Rail "
        for body, site in (("MAXLENGTH -2", "-2"), ("BULKRESISTANCE deficit", "deficit"),
                           ("BULKMINWIDTH deficit / 2", "deficit / 2"), ("MAXRATIO (1 / 3)", "(1 / 3)"),
                           ("Post MAXAREA -.1", "-.1"), ("Post RSH -5 MAXLENGTH 1 MAXAREA 3", "-5")):
            with self.subTest(body=body):
                self.trees(prefix + body)
                self.check(prefix + body, INVALID, site, strict=False)
        self.check(prefix + "MAXAREA 2", SHAPE, "MAXAREA 2")
        self.check(prefix + "Post MAXRATIO 3", SHAPE, "MAXRATIO 3")
        for tail in ("", "\nLAYER Keep 67"):
            self.trees(HEAD + tail)
            self.check(HEAD + tail, "semantic.directive.missing_argument", HEAD)

    def test_bulk_conflicts_in_reachable_branches(self):
        bulk = HEAD + " Rail BULKRESISTANCE 3"
        conflict = "semantic.pex.bulk_resistance"
        for kind in ("SHEET", "RHO"):
            model = "RESISTANCE " + kind + " rail [7 9]"
            self.check(LAYERS + model + "\n" + bulk, conflict, "Rail")
            self.check(LAYERS + bulk + "\n" + model, conflict, "Rail")
            self.check(LAYERS + "#IFDEF choice\n" + model + "\n#ELSE\n" + bulk + "\n#ENDIF")
            self.check(LAYERS + "#IFDEF choice\n" + model + "\n#ENDIF\n" + bulk,
                       conflict, "Rail", strict=False, severity="warning")
        self.check("LAYER deck::rail 84\nRESISTANCE SHEET deck::Rail [6]\n" + HEAD +
                   " DECK::RAIL BULKRESISTANCE 5", conflict, "DECK::RAIL")
        self.check(LAYERS + "RESISTANCE SHEET Post [5]\n" + bulk)

    def test_next_statement(self):
        for body in ("Rail", "Rail MAXLENGTH 7", "Rail Post TRIM_VIAS MERGE",
                     "Rail Post RSH 3 MAXLENGTH .8\nMAXAREA 4"):
            row = HEAD + " " + body
            for tail in ("MAXAREA = COPY Rail", "RSH::dest = COPY Rail", "TC1 { COPY Rail }",
                         "TRIM_VIAS AND Rail", "Post AND Rail", "LAYER Keep 69", HEAD + " Rail TC1 -.3"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))

    def test_invalid_fields(self):
        for body, site in (
            ("TC1 4", "TC1"), ("9 MAXLENGTH 1", "9"), ("Rail Post Extra", "Extra"),
            ("Rail TC1", ""), ("Rail MAXLENGTH TC2 .4", "TC2"), ('Rail TC2 "0"', '"0"'),
            ("Rail MAXLENGTH (TC1)", "("), ("Rail SLOTTED 4", "4"),
            ("Rail ALLANGLE\nALLANGLE", "ALLANGLE"), ("Rail TC1 1\nTC1 2", "TC1"),
            ("Rail RSH 3 MAXLENGTH 4 MAXAREA 5", "RSH"), ("Rail Post RSH 3", ""),
            ("Rail Post RSH 3 MAXAREA 7", "MAXAREA"), ("Rail Post RSH 1 MAXLENGTH 2", ""),
            ("Rail Post RSH 1 MAXLENGTH 2 MAXAREA 3 TC1 0", "TC1"),
            ("Rail TRIM_VIAS MERGE", "TRIM_VIAS"), ("Rail Post TRIM_VIAS", ""),
            ("Rail Post TRIM_VIAS Wrong", "Wrong"), ("Rail Post TRIM_VIAS NO MAXAREA 7", "MAXAREA"),
            ("Rail Post TC1 0 TRIM_VIAS YES", "TRIM_VIAS"), ("Rail ALLANGLE [ inner = 4 ]", "["),
        ):
            with self.subTest(body=body):
                self.check(HEAD + " " + body, SYNTAX, site)

    def test_recovery(self):
        for body in ("Rail Post RSH .3\nMAXLENGTH 4\nMAXAREA", "Rail Post RSH 1\nMAXAREA\n3",
                     "Rail Post TRIM_VIAS", "Rail TRIM_VIAS MERGE", "Rail TC2\n1 +",
                     "Rail TC2 1\n+", "Rail TC1 3\nTC1\n2", "Rail MAXRATIO [ inner = 3 ]"):
            for following in ("MAXAREA = COPY Rail", "TC1::dest = COPY Rail", "RSH { COPY Rail }",
                              "Post AND Rail", "LAYER Keep 7"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        self.assert_recovery(HEAD + " " + body, gap, following)
        for body, site in (("Rail::", "::"), ("Rail Post:", ":"), ("Rail MAXLENGTH gain::", "::")):
            bad = HEAD + " " + body
            following = "Keep = COPY Rail"
            self.check(bad + "\n" + following, SYNTAX, site)
            self.assert_recovery(bad, "\n", following)
        self.assert_recovery(HEAD + " Rail TC1 3 + gain::", "\n", "Keep = COPY Rail")

    def assert_recovery(self, bad, gap, following):
        src = bad + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
