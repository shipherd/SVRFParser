"""Typed fin layers, equivalence tags, guarded conflicts and statement recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_fin
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


FIN = "PEX FIN"
ELAYER = "PEX ELAYER"
CONFLICT = "semantic.pex.elayer_conflict"
UNDEFINED = "semantic.reference.undefined"
LAYERS = "LAYER StripeX 31\nLAYER StripeY 32\n"


class PexFinTests(CrossParserChecks):
    def test_located_fields_and_spelling(self):
        layers = (("sTripeX", ast.LayerRef("STRIPEX")),
                  ('pex::"Upper Region"', ast.LayerRef("PEX::Upper Region")),
                  ("Layer:09", ast.LayerRef("LAYER:09")),
                  ('"Lower Rail"', ast.StringLiteral("Lower Rail")),
                  ("28", ast.NumberLiteral(28)))
        for command, tag in ((FIN, ()), (ELAYER, (("mIxTag", ast.TraceName("mIxTag")),)),
                             (ELAYER, (('Layer::"Set A"', ast.TraceName('Layer::"Set A"')),)),
                             (ELAYER, (('"Set B"', ast.StringLiteral("Set B")),))):
            with self.subTest(command=command, tag=tag):
                expected = tag + layers
                head = "pEx /* split */\n " + command.split()[1].lower()
                body = head + "\n " + " // wrap\r\n ".join(raw for raw, _ in expected)
                src = "  " + body + " // end\nLAYER Kept 48"
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, kept.name), (command.split(), "KEPT"))
                self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                self.assertEqual(node.source_text, body)
                roles = ["literal"] * len(tag) + ["layer"] * len(layers)
                self.assertEqual(list(pex_fin.fields(node)), list(zip(roles, node.arguments, strict=True)))
                contexts = annotate_expression_contexts(tree)
                for arg, role, (raw, want) in zip(node.arguments, roles, expected, strict=True):
                    self.assertTrue(arg.structurally_equal(want))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                    self.assertEqual(arg.source_text, raw)
                    if isinstance(arg, ast.Expression):
                        self.assertEqual(contexts.semantic_context_for(arg), role)
                self.assertEqual(SvrfPrinter().emit(node), command + " " + " ".join(raw for raw, _ in expected))

    def test_numeric_layer_ids(self):
        for prefix in (FIN, ELAYER + ' "11"'):
            src = prefix + ' 0 00031 1048575 "31"'
            tree, _ = self.trees(src)
            node, = tree.statements
            for arg, raw in zip(node.arguments[-4:-1], ("0", "00031", "1048575"), strict=True):
                self.assertIsInstance(arg, ast.NumberLiteral)
                self.assertEqual((arg.source_text, arg.value), (raw, int(raw)))
            self.assertIsInstance(node.arguments[-1], ast.StringLiteral)
            self.check(src, UNDEFINED, '"31"')
            self.check('LAYER "31" 82\n' + src)
            self.check(prefix + " 0001048576 6", "semantic.pex.layer_number", "0001048576")
            self.check(prefix + " 6 1048576", "semantic.pex.layer_number", "1048576", strict=False)

    def test_layer_lookup(self):
        src = ('PEX FIN thinX "StripeX" Lib::Hi\nPEX ELAYER LabelX ThinX 23 stripeY\n'
               + LAYERS + "LAYER Lib::Hi 83\nThinX = StripeX AND StripeY")
        self.trees(src)
        self.check(src)
        for row, site in ((FIN + " AbsentX", "AbsentX"), (ELAYER + " LabelX Lib::Lost 6", "Lib::Lost"),
                          (ELAYER + ' LabelX 2 "Missing Y"', '"Missing Y"'),
                          (ELAYER + " LabelX 2 3 LabelX", "LabelX")):
            self.check(row, UNDEFINED, site)
            self.check(row, UNDEFINED, site, strict=False, severity="warning")
        for row in ('PEX FIN ""', 'PEX ELAYER "" 6 7', 'PEX ELAYER GroupX "" 7', 'PEX ELAYER GroupX 6 ""'):
            self.check(row, "semantic.directive.invalid_value", '""')
        self.check("DMACRO ApplyX InA InB {\nPEX FIN InA\nPEX ELAYER TagX InA InB\n}")
        self.check("#IFDEF Gate\nLAYER StripeX 31\n#ENDIF\nPEX FIN StripeX",
                   "semantic.reference.conditional", "StripeX", strict=False, severity="warning")

    def test_head_collisions(self):
        for command in (FIN, ELAYER):
            word = command.split()[1]
            for suffix in (word+"S", '"'+word+'"', word+":3", word+"::Region", word+" = COPY 1", word+" { COPY 1 }"):
                with self.subTest(suffix=suffix):
                    src = "PEX " + suffix
                    found = match_tokens(list(Lexer(src).tokens()), 0)
                    self.assertTrue(found is None or found[0].name != command)
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[0].keywords, ["PEX"])
                    if "=" in suffix or "{" in suffix:
                        self.assertEqual(tree.statements[1].source_text, suffix)

    def test_statement_boundaries(self):
        for first in (FIN + " StripeX", FIN + ' "StripeX" 18', ELAYER + " TagX 3 4",
                      ELAYER + ' TagX 3 "StripeX" Lib::Hi'):
            for tail in ("Keep::Key = COPY 1", '"Kept" { COPY 2 }', "LAYER Kept 73", "COPY 4",
                         "AND 7 9", "LeftX AND RightY", "7 AND 8", "LeftX AND COPY RightY",
                         "(LeftX AND RightY) INTERACT ThirdZ", "LeftX NOT INTERACT RightY",
                         "PEX FIN 4", "PEX ELAYER NewTag 1 2", "PEX MAP ModelX StripeX"):
                for gap in (" ", " // split\n "):
                    with self.subTest(first=first, tail=tail, gap=gap):
                        tree, _ = self.trees(first + gap + tail)
                        node, following = tree.statements
                        self.assertEqual((node.source_text, following.source_text), (first, tail))
        for command in (FIN, ELAYER):
            for tail in ("", " LAYER KeepX 73", "\nKeepX = COPY 1", " 3 AND 4"):
                self.check(command + tail, "semantic.directive.missing_argument", command)

    def assert_recovery(self, body, site, gap, tail):
        src = body + gap + tail
        at = src.rindex(site)
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", at, at+len(site))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, tail))
        self.assertEqual((error.start_offset, error.end_offset), (0, len(body)))
        self.assertEqual((kept.start_offset, kept.end_offset), (len(body+gap), len(src)))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(body))), (type(kept).__name__, (len(body+gap), len(src)))])

    def test_incomplete_equivalence(self):
        for body in (ELAYER + " TagX", ELAYER + " TagX 8"):
            self.check(body, "validation.parse_error")
            for tail, site in (("Kept = COPY 2", "Kept"), ("Kept { COPY 1 }", "Kept"),
                               ("3 AND 4", "3"), ("LAYER Kept 51", "LAYER"), ("PEX FIN 17", "PEX")):
                with self.subTest(body=body, tail=tail):
                    self.assert_recovery(body, site, " ", tail)

    def test_malformed_fields(self):
        for body, site in (("FIN 3.5", "3.5"), ("FIN -1", "-"), ("FIN 1 + 2", "+"),
                           ("FIN 8::Hi", "8"), ("FIN Part?", "Part?"), ("FIN Lib::", "::"),
                           ("FIN 7, 8", ","), ("FIN 3 [ A = 4\n B = 7 ]", "["),
                           ("ELAYER 5 6 7", "5"), ("ELAYER TagX 3 8e2", "8e2"),
                           ("ELAYER Lib::", "::"), ("ELAYER TagX 3 Bad:", ":"),
                           ('ELAYER TagX 3 "Open', '"Open'), ('ELAYER "Open', '"Open'),
                           ("ELAYER TagX 8 (InnerX = COPY 9)", "(")):
            with self.subTest(body=body):
                self.assert_recovery("PEX " + body, site, "\n", "KeepX = COPY 1")
        self.assert_recovery("PEX FIN Broken::", "::", " ", "KeepX = COPY 1")

    def test_map_conflicts(self):
        group = ELAYER + " LabelX StripeX 8"
        mapping = "PEX MAP ModelX StripeY"
        self.check(LAYERS + FIN + " StripeX\n" + mapping)
        self.check(LAYERS + group + "\nPEX DEF MAP SourceX StripeX")
        for first, second in ((group, mapping), (mapping, group)):
            self.check(LAYERS + first + "\n" + second, CONFLICT, group, strict=False)
            self.check(LAYERS + "#IFDEF Gate\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        start = LAYERS + "#IFDEF Gate\n" + mapping
        partial = start + "\n#ENDIF\n" + group
        self.check(partial, CONFLICT, group, strict=False, severity="warning")
        self.check(partial, CONFLICT, group)
        self.check(start + "\n#ELSE\n" + mapping + "\n#ENDIF\n" + group, CONFLICT, group, strict=False)

    def test_ignore_interactions(self):
        group = ELAYER + " LabelX StripeY 12"
        for use in ("PEX IGNORE CAPACITANCE ALL StripeX", "PEX IGNORE INDUCTANCE StripeX"):
            self.check(LAYERS + use + "\n" + group, CONFLICT, use, strict=False)
            self.check(LAYERS + group + "\n" + use, CONFLICT, use)
            self.check(LAYERS + "#IFDEF Gate\n" + group + "\n#ELSE\n" + use + "\n#ENDIF")
            self.check(LAYERS + "#IFDEF Gate\n" + group + "\n#ENDIF\n" + use,
                       CONFLICT, use, strict=False, severity="warning")
            self.check(LAYERS + use + "\n" + ELAYER, "semantic.directive.missing_argument", ELAYER)
            for other in ('PEX "ELAYER" KeyX 4 5', "PEX ELAYER::KeyX 4 5", "PEX FIN StripeY"):
                self.check(LAYERS + use + "\n" + other)
