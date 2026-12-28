"""SPICE flag grammar, field ownership and guarded warning settings."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "LVS SPICE OPTION"
PINS = "LVS SPICE ALLOW FLOATING PINS"
IGNORED = "semantic.lvs_spice.ignored_option"
INVALID = "semantic.directive.invalid_value"


class SpiceOptionTests(CrossParserChecks):
    def test_flag_combinations_and_spans(self):
        for flags in ("f", "s", "X", "fS", "fx", "Sx", "fSx"):
            for gap in (" ", "/* next */", " // more\r\n "):
                with self.subTest(flags=flags, gap=gap):
                    src = gap.join(("lVs", "SpIce", "option", *flags))
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), src))
                    start = len(src) - len(gap.join(flags))
                    for field, spelling in zip(node.arguments, flags, strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments, field.source_text),
                                         (spelling.upper(), [], spelling))
                        self.assertEqual((field.start_offset, field.end_offset), (start, start + 1))
                        start += 1 + len(gap)

    def test_missing_and_invalid_flags(self):
        for following in ("", " LAYER Keep 7", "\nF = COPY 1", " S::Local = COPY 1", " X { COPY 1 }"):
            with self.subTest(following=following):
                src = HEAD + following
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].source_text, HEAD)
                self.assertEqual(len(tree.statements), 1 + bool(following))
                self.check(src, "semantic.directive.missing_argument", HEAD)
        for tail, site in (("f F", "F"), ("S s X", "s"), ("X\nx", "x"), ("S f", "f"),
                           ("X S", "S"), ("F X s", "s"), ("FSX", "FSX"), ("NONE", "NONE"),
                           ("F MiXeD X", "MiXeD"), ('"F"', '"F"'), ("S x1", "x1")):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)

    def test_adjacent_statements(self):
        prefix = "LAYER Base 1\nLAYER S 2\n"
        body = HEAD + " f"
        for following in ("X = COPY Base", "s::Gate = COPY Base", '"S" { COPY Base }',
                          "S AND Base", "(Base) OR S", "AND Base S", "LAYER Keep 7",
                          "SOURCE PATH Cases/MiXeD.spi", HEAD + " S X"):
            for gap in (" ", " // end\r\n"):
                with self.subTest(following=following, gap=gap):
                    src = prefix + body + gap + following
                    self.check(src)
                    tree, _ = self.trees(src)
                    first, kept = tree.statements[2:]
                    self.assertEqual((first.source_text, kept.source_text), (body, following))
                    self.assertEqual((first.end_offset, kept.start_offset),
                                     (len(prefix + body), len(prefix + body + gap)))
                    if following.startswith("SOURCE"):
                        self.assertEqual(kept.arguments, ["Cases/MiXeD.spi"])

    def test_false_prefix(self):
        for name in ("OPTIONS", "OPTION2", '"OPTION"'):
            with self.subTest(name=name):
                tree, _ = self.trees("LVS SPICE " + name + " F")
                node, = tree.statements
                self.assertEqual((node.keywords, node.arguments), (["LVS", "SPICE"], [name.strip('"'), "F"]))

    def test_option_starts_a_definition(self):
        for following in ("OPTION = COPY Base", "OPTION::Local = COPY Base", "OPTION { COPY Base }"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    tree, _ = self.trees("LVS SPICE" + gap + following)
                    short, kept = tree.statements
                    self.assertEqual((short.keywords, short.arguments), (["LVS", "SPICE"], []))
                    self.assertEqual((short.source_text, kept.source_text), ("LVS SPICE", following))

    def test_guarded_floating_pin_control(self):
        off, request = PINS + " nO", HEAD + " f S X"
        for src in (request + " " + off, off + "\n" + request,
                    "#IFDEF Test\n" + off + "\n#ENDIF\n" + request):
            with self.subTest(src=src):
                self.trees(src)
                self.check(src, IGNORED, "f", strict=False, severity="warning")
                self.check(src, IGNORED, "f")
        self.check("#IFDEF Test\n" + off + "\n#ELSE\n" + request + "\n#ENDIF")
        self.check(PINS + " YES\n" + request)
        self.check(off + "\n" + HEAD + " S X")
        self.check(off + "\n" + HEAD + " F f", INVALID, "f")
        malformed = PINS + ' "NO"'
        self.check(malformed + "\n" + request, INVALID, malformed)

    def test_syntax_recovery(self):
        for tail, site in (("f, S", ","), ("X::Bad", "X"), ("F [ q = 1 ] S", "["), ("F 123", "123")):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    body = HEAD + " " + tail
                    following = "LAYER Keep 7"
                    src = body + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, warnings = parse_with_diagnostics(src)
                    warning, = warnings
                    start = src.index(site)
                    self.assertEqual((warning.code, warning.start_offset, warning.end_offset),
                                     ("parser.parse_error", start, start + len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertIsInstance(kept, ast.LayerDef)
                    self.assertEqual((error.source_text, kept.source_text), (body, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        error, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(body))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (len(body + gap), len(src))))
