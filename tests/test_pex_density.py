"""Inline PEX density selectors, weighted windows and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX DENSITY "
PREFIX = "LAYER Track 37\n"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
DUPLICATE = "semantic.pex.duplicate_density_actual"


class PexDensityTests(CrossParserChecks):
    def test_inline_selectors(self):
        for layer, selector, value in (
            ("track", "actual", "yes"), ("Track", "ACTUAL", "NO"),
            ("Track", "context", "2.7e-1"), ("Track", "ESTIMATE", "0"),
            ("", "mode", "wrap"), ("Track", "mode", "backup"),
            ("Track", "MODE", "truncate"), ("", "mode", "context"),
            ("Track", "mode", "context center"),
        ):
            with self.subTest(layer=layer, selector=selector, value=value):
                row = " // split\r\n  ".join(filter(None, ("pex", "density", layer, selector, *value.split())))
                src = PREFIX + row
                tree, _ = self.trees(src)
                self.check(src)
                _, node = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), row))
                *names, option = node.arguments
                self.assertEqual([n.name for n in names], [layer.upper()] if layer else [])
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), (selector.upper(), row[row.index(selector):]))
                field, = option.arguments
                if selector.upper() in {"CONTEXT", "ESTIMATE"}:
                    self.assertIsInstance(field, ast.NumberLiteral)
                    self.assertEqual((field.value, field.source_text), (float(value), value))
                else:
                    mode, *suffix = value.upper().split()
                    self.assertEqual((field.kind, [arg.kind for arg in field.arguments]), (mode, suffix))

    def test_window_groups_and_spans(self):
        left = "window 31\n27 .375\nstep 3.5 7\ncontext center"
        right = "WINDOW 81 44 0.625 wrap"
        row = HEAD + "Track " + left + "\n  " + right
        tree, _ = self.trees(PREFIX + row)
        self.check(PREFIX + row)
        _, node = tree.statements
        layer, first, second = node.arguments
        self.assertEqual((node.source_text, layer.name), (row, "TRACK"))
        self.assertEqual((first.kind, first.source_text), ("WINDOW", left))
        self.assertEqual((second.kind, second.source_text), ("WINDOW", right))
        *dims, step, mode = first.arguments
        self.assertEqual([v.value for v in dims], [31, 27, .375])
        self.assertEqual((step.kind, step.source_text), ("STEP", "step 3.5 7"))
        self.assertEqual([v.source_text for v in step.arguments], ["3.5", "7"])
        self.assertEqual((mode.kind, mode.source_text), ("CONTEXT", "context center"))
        self.assertEqual(mode.arguments[0].source_text, "center")
        *dims, wrap = second.arguments
        self.assertEqual([v.value for v in dims], [81, 44, .625])
        self.assertEqual((wrap.kind, wrap.arguments), ("WRAP", []))

    def test_qualified_names_and_reference_roles(self):
        prefix = 'LAYER "MODE" 12\nLAYER mode::Rail 23\nVARIABLE step::inc 3\nVARIABLE frac .25\n'
        rows = [HEAD + '"MODE" ESTIMATE frac * 2',
                HEAD + 'mode::Rail WINDOW step::inc (2 + 5) frac STEP 1 step::inc BACKUP']
        src = prefix + " ".join(rows)
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements[-2:]], rows)
        self.assertIsInstance(tree.statements[-2].arguments[0], ast.StringLiteral)
        layer, window = tree.statements[-1].arguments
        self.assertEqual((layer.name, window.arguments[0].name), ("MODE::RAIL", "STEP::INC"))
        self.assertIsInstance(window.arguments[1], ast.BinaryOp)
        self.assertEqual(window.arguments[-2].arguments[1].name, "STEP::INC")
        tree, _ = self.trees(HEAD + 'layer::"Inner Trace" ESTIMATE context::"Top Value"')
        layer, estimate = tree.statements[0].arguments
        self.assertEqual((layer.name, estimate.arguments[0].name), ("LAYER::Inner Trace", "CONTEXT::Top Value"))
        self.trees(HEAD + 'Track ESTIMATE (context::"Top Value" * .37)')
        self.check(PREFIX + HEAD + '"" ACTUAL YES', INVALID, '""')
        self.check(PREFIX + HEAD + "Absent MODE WRAP", "semantic.reference.undefined", "Absent")
        self.check(PREFIX + HEAD + "Track WINDOW 8 STEP 2 miss", "semantic.reference.scalar_undefined", "miss")
        self.check(PREFIX + HEAD + "Track CONTEXT rho\nVARIABLE RHO .25", "semantic.variable.before_definition", "rho")

    def test_scalar_domains(self):
        prefix = PREFIX + "VARIABLE bad 1.35\n" + HEAD + "Track "
        for field in ("CONTEXT 1", "ESTIMATE 0", "ESTIMATE 1", "WINDOW 4", "WINDOW 3 7",
                      "WINDOW 3 8 0", "WINDOW 4 6 1 STEP 2 3", "WINDOW 3 2 .2 WINDOW 7 4 .3"):
            self.trees(prefix + field)
            self.check(prefix + field)
        for field, site in (("CONTEXT 0", "0"), ("CONTEXT bad", "bad"), ("ESTIMATE -.05", "-.05"),
                            ("ESTIMATE (bad * 2)", "(bad * 2)"), ("WINDOW 0", "0"),
                            ("WINDOW 12 -2", "-2"), ("WINDOW 7 5 -.01", "-.01"),
                            ("WINDOW 7 4 bad", "bad"), ("WINDOW 9 STEP 0 1", "0"),
                            ("WINDOW 9 STEP 2 (1 - 1)", "(1 - 1)")):
            with self.subTest(field=field):
                self.trees(prefix + field)
                self.check(prefix + field, INVALID, site)
        self.check(prefix + "WINDOW 5 STEP 4 3 / 0", "semantic.numeric.domain", "3 / 0")

    def test_multiple_windows_require_all_weights(self):
        for short in ("WINDOW 13", "WINDOW 4 5 STEP 1 2", "WINDOW 7 3 CONTEXT CENTER"):
            full = "WINDOW 8 9 .6 TRUNCATE"
            for pair in ((short, full), (full, short)):
                with self.subTest(pair=pair):
                    src = PREFIX + HEAD + "Track " + "\n".join(pair)
                    self.trees(src)
                    self.check(src, SHAPE, short)

    def test_actual_per_layer_per_configuration(self):
        first = HEAD + "track ACTUAL YES"
        other = HEAD + '"Track" ACTUAL NO'
        modes = [HEAD + "MODE WRAP", HEAD + "Track MODE BACKUP", HEAD + "Track MODE CONTEXT"]
        src = PREFIX + "LAYER ViaX 41\n" + "\n".join([first, HEAD + "ViaX ACTUAL YES", *modes])
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + other, DUPLICATE, other)
        partial = PREFIX + "#IFDEF use_fill\n" + first + "\n"
        both = partial + "#ELSE\n" + other + "\n#ENDIF"
        self.trees(both)
        self.check(both)
        self.check(both + "\n" + first, DUPLICATE, first)
        self.check(partial + "#ENDIF\n" + other, DUPLICATE, other, strict=False, severity="warning")

    def test_malformed_fields(self):
        for row, site in (
            ("", ""), ("Track", ""), ("ACTUAL YES", "ACTUAL"), ("CONTEXT .6", "CONTEXT"),
            ("ESTIMATE .1", "ESTIMATE"), ("WINDOW 9", "WINDOW"), ("13 MODE WRAP", "13"),
            ("Track ACTUAL", ""), ("Track ACTUAL 1", "1"), ("Track ACTUAL YES NO", "NO"),
            ("Track ESTIMATE STEP", "STEP"), ('Track CONTEXT "0.4"', '"0.4"'),
            ("Track ESTIMATE [ z = 2 ]", "["), ("Track CONTEXT (MODE)", "("),
            ("MODE", ""), ("MODE CENTER", "CENTER"), ("MODE WRAP CENTER", "CENTER"),
            ("Track MODE CONTEXT CENTER CENTER", "CENTER"), ("Track MODE WRAP BACKUP", "BACKUP"),
            ("Track WINDOW", ""), ("Track WINDOW 1 2 .5 4", "4"), ("Track WINDOW STEP 2 3", "STEP"),
            ("Track WINDOW 7 STEP 3", ""), ("Track WINDOW 9 STEP 4\nWRAP", "WRAP"),
            ("Track WINDOW 9 BACKUP STEP 5 6", "STEP"), ("Track WINDOW 5 STEP 2 1\nSTEP 1 1", "STEP"),
            ("Track WINDOW 13 CENTER", "CENTER"), ("Track WINDOW 9 CONTEXT CENTER\nACTUAL NO", "ACTUAL"),
            ("Track WINDOW 7 3 .5 WINDOW", ""),
        ):
            with self.subTest(row=row):
                self.check((HEAD + row).rstrip(), "validation.parse_error", site)

    def test_following_statement(self):
        for row in ("MODE CONTEXT", "Track ACTUAL YES", "Track WINDOW 11", "Track WINDOW 9 STEP 2 7 CONTEXT"):
            for tail in ("STEP = COPY Track", "CENTER = COPY Track", "WINDOW { COPY Track }",
                         "mode::kept = COPY Track", "1 AND Gate", HEAD + "OUTSIDE .28"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(HEAD + row + gap + tail)
                        node, following = tree.statements
                        self.assertEqual((node.source_text, following.source_text), (HEAD + row, tail))
                        if tail.startswith(HEAD):
                            self.assertEqual(following.keywords, ["PEX", "DENSITY", "OUTSIDE"])

    def test_recovery(self):
        for row in ("MODE", "Track ACTUAL", "Track ESTIMATE -", "Track CONTEXT [ x = 2 ]",
                    "Track WINDOW 11\nSTEP 3", "Track WINDOW 7 3 .5 WINDOW", "Track MODE WRAP\nCENTER",
                    "Track WINDOW 12 STEP 2\nCONTEXT", "Track ESTIMATE 2\n+", "layer::", "layer\n::",
                    "Track ESTIMATE gain:"):
            for tail in ("WINDOW = COPY Track", "STEP::out = COPY Track", "CENTER { COPY Track }",
                         "Track AND Gate", "LAYER Keep 9", HEAD + "MODE WRAP"):
                for gap in (("\n",) if row.endswith(":") else (" ", "\n")):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        bad = HEAD + row
                        src = bad + gap + tail
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
