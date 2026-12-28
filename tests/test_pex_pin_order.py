"""Pin order choices, filename fields, command guards and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX PIN ORDER"
SYNTAX = "validation.parse_error"


class PinOrderTests(CrossParserChecks):
    def test_sources_and_flags(self):
        for source, flags in (
            ("lAyOut", ()), ("Source", ()), ("Source", ("AllPins",)),
            ("FiLe", ()), ("FiLe", ("NoXRef",)), ("FiLe", ("AllPins",)),
            ("FiLe", ("NoXRef", "AllPins")),
        ):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(source=source, flags=flags, gap=gap):
                    path = ['"Data A/Ports.ord"'] if source.upper() == "FILE" else []
                    fields = [gap.join([source, *path]), *flags]
                    body = gap.join(["pEx", "pIN", "order", *fields])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    for opt, raw, key in zip(node.arguments, fields, (source, *flags), strict=True):
                        self.assertIsInstance(opt, ast.GeometryOption)
                        self.assertEqual((opt.kind, opt.source_text), (key.upper(), raw))
                        self.assertEqual((opt.start_offset, opt.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                        if opt.kind == "FILE":
                            name, = opt.arguments
                            self.assertIsInstance(name, ast.StringLiteral)
                            self.assertEqual((name.value, name.source_text), (path[0][1:-1], path[0]))
                            self.assertEqual((name.start_offset, name.end_offset), (src.index(path[0]), opt.end_offset))
                        else:
                            self.assertEqual(opt.arguments, [])

    def test_filename_not_a_keyword_or_reference(self):
        for raw in ('"allpins"', '"NOXREF"', '"/Work/Run A/Pins.lst"', "TopPins", "Layer/Map-03.Pins",
                    "Source::Ports", "AllPins/Top.Ord", "NoXref-run", "../Net/Order.tab", r'"Data\\pins\\RunA"',
                    "$OUT/PinMap", "${OUT}/Top/Pins.Ord"):
            with self.subTest(raw=raw):
                prefix = HEAD + " FILE\n  "
                src = prefix + raw + " NOXREF ALLPINS"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                option, noxref, allpins = node.arguments
                self.assertEqual([option.kind, noxref.kind, allpins.kind], ["FILE", "NOXREF", "ALLPINS"])
                self.assertEqual(option.source_text, "FILE\n  " + raw)
                name, = option.arguments
                self.assertEqual((name.start_offset, name.end_offset), (len(prefix), len(prefix + raw)))
                self.assertEqual(name.source_text, raw)
                if raw.startswith('"'):
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, raw[1:-1].replace("\\\\", "\\"))
                else:
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, raw)

    def test_false_heads(self):
        for tail in ("ORDERED", '"ORDER"', "ORDER::Aux", "ORDER:7", "ORDER = COPY 1", "ORDER { COPY 1 }"):
            self.assertIsNone(match_tokens(Lexer("PEX PIN " + tail).tokens(), 0))
        for following in ("ORDER = COPY 1", "ORDER::Aux = COPY 1", "ORDER { COPY 2 }"):
            tree, _ = self.trees("PEX PIN " + following)
            first, second = tree.statements
            self.assertEqual((first.source_text, second.source_text), ("PEX PIN", following))

    def test_adjacent_statements(self):
        for choice in ("LAYOUT", "SOURCE", "SOURCE ALLPINS", 'FILE "In.Ord"', "FILE Pins NOXREF"):
            body = HEAD + " " + choice
            for tail in ("ALLPINS = COPY 1", "NoXref::Aux = COPY 1", "ALLPINS { COPY 2 }", "PATH = COPY 2",
                         "LAYER Trace 17", "LAYOUT PRIMARY Grid", "SOURCE PATH Net.cir", "1 AND 2",
                         "(1) AND 2", "AND 1 2", HEAD + " LAYOUT"):
                for gap in (" ", "\n"):
                    with self.subTest(choice=choice, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (body, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(body), len(body + gap)))

    def test_invalid_fields(self):
        for suffix, site in (
            ("", ""), (" Other", "Other"), (' "SOURCE"', '"SOURCE"'), (" LAYOUT::Mode", "LAYOUT"),
            (" ALLPINS", "ALLPINS"), (" LAYOUT ALLPINS", "ALLPINS"), (" LAYOUT NOXREF", "NOXREF"),
            (" SOURCE NOXREF", "NOXREF"), (" SOURCE\nLAYOUT", "LAYOUT"), (" SOURCE FILE Pins", "FILE"),
            (" SOURCE ALLPINS ALLPINS", "ALLPINS"), (" SOURCE AllPins::Aux", "AllPins"),
            (" FILE", ""), (" FILE NOXREF", "NOXREF"), (" FILE\nALLPINS", "ALLPINS"),
            (" FILE A NOXREF NOXREF", "NOXREF"), (" FILE A ALLPINS NOXREF", "NOXREF"),
            (" FILE A ALLPINS\nALLPINS", "ALLPINS"), (" FILE A NOXREF\nExtra", "Extra"),
            (' FILE "A" "B"', '"B"'), (" FILE A NOXREF-x", "NOXREF"), (' FILE "Bad', '"Bad'),
            (" FILE Pins::", "::"), (" FILE [ inner = 7 ]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)
        src = HEAD + ' FILE "" NOXREF ALLPINS'
        self.trees(src)
        self.check(src, "semantic.directive.invalid_value", '""')

    def test_recovery(self):
        for suffix, site in (("", None), (" FILE", None), (" FILE Bad::", "::"), (" FILE [ X = 7 ]", "["),
                             (" LAYOUT\nALLPINS", "ALLPINS"), (" FILE Row ALLPINS\nNOXREF", "NOXREF")):
            body = HEAD + suffix
            for tail in ("NOXREF = COPY 1", "ALLPINS::Aux { COPY 2 }", "1 AND 2", "LAYER Trace 5",
                         "SOURCE PRIMARY Grid", "LAYOUT PATH Mask.gds", HEAD + " SOURCE"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
                        src = body + gap + tail
                        start = body.rindex(site) if site else len(body + gap)
                        end = start + len(site or tail.split()[0].partition("::")[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", start, end)])
                        tree, ds = parse_with_diagnostics(src)
                        diag, = ds
                        self.assertEqual((diag.code, diag.start_offset, diag.end_offset),
                                         ("parser.parse_error", start, end))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body + gap), len(src))))
