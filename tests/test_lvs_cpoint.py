"""Literal net correspondences, guard-aware conflicts and relaxation options."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PAIR = "LVS CPOINT"
RELAX = "LVS RELAX INITIAL CPOINTS"
SYNTAX = "validation.parse_error"
CONFLICT = "semantic.lvs_cpoint.conflict"


class LvsCpointTests(CrossParserChecks):
    def test_literal_names(self):
        for names in (("MixEd", "senseB"), ("007", "03"), ("01a", '"XTile/XAmp/N[4]"'),
                      ('"Path With Space/Branch"', '"src:Bus<3>"'), ('"LAYER"', '"COPY"')):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(names=names, gap=gap):
                    body = gap.join(("lVs", "cPoint", *names))
                    src = "  " + body + " // trailing"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, PAIR.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    roles = annotate_expression_contexts(tree)
                    for field, raw in zip(node.arguments, names, strict=True):
                        start = src.index(raw)
                        self.assertEqual((field.start_offset, field.end_offset), (start, start + len(raw)))
                        self.assertEqual(field.source_text, raw)
                        if raw.startswith('"'):
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertEqual(field.value, raw[1:-1])
                            self.assertEqual(roles.semantic_context_for(field), "literal")
                        else:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, raw)

    def test_relax_modes_and_phrases(self):
        for mode in (["None"], ["seLect"], ["SELECT", "Soft Only"]):
            for strict in ([], ["sTrIcT"]):
                for gap in (" ", "\n/* gap */ "):
                    with self.subTest(mode=mode, strict=strict, gap=gap):
                        options = mode + strict
                        src = gap.join((RELAX.lower() + " " + " ".join(options)).split())
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertEqual(node.keywords, RELAX.split())
                        self.assertEqual(node.source_text, src)
                        for field, phrase in zip(node.arguments, options, strict=True):
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (phrase.upper(), []))
                            raw = gap.join(phrase.split())
                            self.assertEqual(field.source_text, raw)
                            self.assertEqual((field.start_offset, field.end_offset),
                                             (src.index(raw), src.index(raw) + len(raw)))

    def test_invalid_operands(self):
        for suffix, site in (("", ""), (" LoNet", ""), (" MiXeD/Path Loc", "/"),
                             (" BusA X2/Mid", "/"), (" NameA,NameB", ","),
                             (" A B\nExtra", "Extra"), (" [ bad = 0 ] Tail", "[")):
            with self.subTest(suffix=suffix):
                self.check(PAIR + suffix, SYNTAX, site)
        for suffix in (' "" rightNet', ' leftNet ""'):
            self.trees(PAIR + suffix)
            self.check(PAIR + suffix, "semantic.directive.invalid_value", '""')
        for suffix, site in (
            ("", ""), (" YES", "YES"), (" STRICT", "STRICT"), (' "NONE"', '"NONE"'),
            (" SELECTED", "SELECTED"), (" SELECT SOFT", ""), (" SELECT SOFT STRICT", "STRICT"),
            (" NONE SOFT ONLY", "SOFT"), (" SELECT ONLY", "ONLY"), (" SELECT NONE", "NONE"),
            (" NONE STRICT\nSTRICT", "STRICT"), (" SELECT STRICT SOFT ONLY", "SOFT"),
            (" SELECT SOFT ONLY\nSOFT ONLY", "SOFT"), (" NONE 4", "4"),
        ):
            with self.subTest(suffix=suffix):
                self.check(RELAX + suffix, SYNTAX, site)

    def test_similar_heads_are_not_typed(self):
        for src in ("LVS CPOINTS Near Far", "LVS CPOINT_EXT Near Far", "LVS RELAX INITIAL CPOINT SELECT",
                    "LVS RELAX INITIAL CPOINTS_EXTRA NONE"):
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertNotIn(node.keywords, (PAIR.split(), RELAX.split()))
                self.assertEqual(node.source_text, src)

    def test_adjacent_statements(self):
        for body in (PAIR + " Lhs Rhs", RELAX + " SELECT", RELAX + " NONE"):
            for following in ("SOFT = COPY Foil", "STRICT::Tail = COPY Base", "STRICT::\nWire = COPY Base",
                              "STRICT { COPY Base }",
                              "SOFT AND Other", "LAYER Kept 19", PAIR + " Ln Sn", RELAX + " SELECT STRICT"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        directive, kept = tree.statements
                        self.assertEqual((directive.source_text, kept.source_text), (body, following))

    def test_recovery(self):
        for bad, site in ((PAIR, None), (PAIR + " One", None), (PAIR + " A B [ x = 1 ]", "["),
                          (PAIR + " Lhs Rhs extra", "extra"), (PAIR + " X/Net Other", "/"),
                          (RELAX, None), (RELAX + " SELECT SOFT", None), (RELAX + " SELECT ONLY", "ONLY")):
            for following, start in (("STRICT::Kept = COPY One", "STRICT"), ("LAYER Base 5", "LAYER"),
                                     ("Result { COPY One }", "Result"), ("Base AND Upper", "Base"),
                                     (PAIR + " Loc Ref", "LVS")):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, following=following, gap=gap):
                        src = bad + gap + following
                        self.check(src, SYNTAX, site or start)
                        tree, diagnostics = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))

    def test_one_to_one_correspondence(self):
        first = PAIR + ' "Tile/P" SourceA\n'
        self.check(first + PAIR + ' "Tile/P" "SourceA"')
        self.check(first + PAIR + ' SourceA "Tile/P"')
        for suffix, site in ((' "Tile/P" Other', '"Tile/P"'), (" Other SourceA", "SourceA")):
            src = first + PAIR + suffix
            self.trees(src)
            self.check(src, CONFLICT, site, strict=False, severity="warning")
            self.check(src, CONFLICT, site)

    def test_case_and_conditional_conflicts(self):
        a = PAIR + " NetA SignalA"
        b = PAIR + " neta SignalB"
        self.check(a + "\n" + b, CONFLICT, "neta")
        for case in ("YES", "NAMES"):
            self.check(a + "\n" + b + "\nLVS COMPARE CASE " + case)
            self.check(a + "\n" + PAIR + " NetA signala\nLVS COMPARE CASE " + case, CONFLICT, "NetA")
        self.check("#IFDEF Mode\n" + a + "\n#ELSE\n" + b + "\n#ENDIF")
        self.check("#IFDEF Mode\n" + a + "\n#ENDIF\n" + b, CONFLICT, "neta", strict=False, severity="warning")
        self.check("#IFDEF Mode\n" + a + "\nLVS COMPARE CASE NAMES\n#ENDIF\n" + b)
