"""Layer-list ownership and diagnostics for the two resistance directives."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_resistance_layers
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BAR = "PEX RESISTANCE BAR VIA"
OPEN = "PEX RESISTANCE OPEN LAYER"
HEADS = (BAR, OPEN)


class PexResistanceLayersTests(CrossParserChecks):
    def test_located_layers(self):
        fields = (
            ("cuTlo", ast.LayerRef("CUTLO")),
            ('"Upper Plate"', ast.StringLiteral("Upper Plate")),
            ('pEx::"Feed B"', ast.LayerRef("PEX::Feed B")),
            ("Layer:09", ast.LayerRef("LAYER:09")),
            ("board::Via:East", ast.LayerRef("BOARD::VIA:EAST")),
        )
        for head in HEADS:
            with self.subTest(head=head):
                names = [raw for raw, _ in fields]
                body = " /* wrap */\r\n ".join(head.lower().split()) + " " + " // more\r\n ".join(names)
                src = "  " + body + " // done"
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (head.split(), body))
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                self.assertEqual(list(pex_resistance_layers.fields(node)), [("layer", a) for a in node.arguments])
                roles = annotate_expression_contexts(tree)
                for arg, (raw, want) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(want))
                    self.assertEqual(roles.semantic_context_for(arg), "layer")
                    self.assertEqual(arg.source_text, raw)
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                formatted = head + " " + " ".join(names)
                self.assertEqual(SvrfPrinter().emit(tree).strip(), formatted)
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(self.native(src, "--strict", "--format").decode().strip(), formatted)

    def test_layer_resolution(self):
        for head in HEADS:
            with self.subTest(head=head):
                self.check(head + ' BendA "leadIn" lib::Plate\n'
                           'LAYER leadIn 33\nLAYER lib::Plate 34\nBendA = COPY leadIn')
                prefix = "LAYER FeedA 35\n" + head + " FeedA "
                for bad in ("LostA", '"Missing B"', "lib::Absent", '"765"'):
                    self.check(prefix + bad, "semantic.reference.undefined", bad)
                    self.check(prefix + bad, "semantic.reference.undefined", bad, strict=False, severity="warning")
                self.check(prefix + '""', "semantic.directive.invalid_value", '""')

    def test_partial_connectivity_is_not_a_layer_inventory(self):
        self.check("LAYER RailA 41\nLAYER RailB 42\nLAYER CutLo 43\nLAYER CutHi 44\n"
                   "CONNECT RailA RailB BY CutLo\n" + BAR + " CutLo CutHi\n" + OPEN + " RailA CutHi")

    def test_false_suffixes(self):
        for head in HEADS:
            prefix, last = head.rsplit(" ", 1)
            for tail in (last + "X PadA", '"' + last + '" PadA', last + "::PadA",
                         last + " = COPY PadA", last + " { COPY PadA }"):
                with self.subTest(head=head, tail=tail):
                    src = prefix + " " + tail
                    match = match_tokens(list(Lexer(src).tokens()), 0)
                    self.assertTrue(match is None or match[0].name != head)
                    if "=" in tail or "{" in tail:
                        tree, _ = self.trees(src)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (prefix, tail))

    def test_statement_boundaries(self):
        for head in HEADS:
            for layers in ("FeedA", 'FeedA "PadB" ns::FeedB'):
                body = head + " " + layers
                for tail in ("OutA = COPY FeedA", "Out::B = COPY FeedA", "MarkA { COPY FeedA }",
                             "LAYER RailA 23", "FeedA AND FeedB", "AND FeedA FeedB", "COPY FeedB",
                             "(FeedA) AND FeedB", "FeedA NOT INTERACT FeedB", BAR + " CutA", OPEN + " PadC",
                             "PEX RESISTANCE PARAMETERS FeedA", "#IFDEF ActiveA\nLAYER PadC 16\n#ENDIF"):
                    with self.subTest(body=body, tail=tail):
                        gap = "\n" if tail.startswith("#") else " "
                        tree, _ = self.trees(body + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (body, tail))

    def recovery(self, body, site, tail, gap="\n"):
        src = body + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        pos = src.rindex(site)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", pos, pos+len(site))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(src)-len(tail), len(src))))

    def test_required_layer(self):
        for head in HEADS:
            self.check(head, "validation.parse_error")
            for tail in ("OutA = COPY BaseA", "MarkA { COPY BaseA }", "LAYER KeepA 17",
                         "LeftA AND RightA", "LeftA AND COPY RightA", "PEX IDEAL BaseA"):
                with self.subTest(head=head, tail=tail):
                    self.recovery(head, tail.split()[0], tail)

    def test_malformed_fields(self):
        for head in HEADS:
            for suffix, site in (("87", "87"), ("CutA\n 1.2", "1.2"), ("CutA, CutB", ","),
                                 ("CutA + CutB", "+"), ("(CutA)", "("), ("CutA(7)", "("),
                                 ("CutA (LeftA AND RightA)", "("), ("(BadA = COPY BaseA)", "("),
                                 ("CutA [ InnerA = 2\n InnerB = 3 ]", "["), ("CutA lib::", "::"),
                                 ("lib:East:", ":"), ('"Broken', '"Broken'), ("lib::Pad?", "Pad?")):
                with self.subTest(head=head, suffix=suffix):
                    self.recovery(head + " " + suffix, site, "KeepA = COPY BaseA")
            self.recovery(head + " lib::", "::", "KeepA = COPY BaseA", " ")
            self.recovery(head + " CutA,", ",", "LeftA AND RightA")
            self.recovery(head + " Cut?", "Cut?", "AND LeftA RightA", " ")
