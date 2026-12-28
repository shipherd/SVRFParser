"""PEX delimiter operands, diagnostics and statement boundaries."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEADS = ("PEX NETLIST REPLICATED_DEVICE DELIMITER", "PEX NETLIST SMASHED_NET DELIMITER",
         "PEX NETLIST SMASHED_DEVICE DELIMITER")
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"


class PexDelimiters(CrossParserChecks):
    def test_string_spelling_and_spans(self):
        for head in HEADS:
            for raw, value in (("'!:'", "!:"), ('"012"', "012"), (r'"D\"x"', 'D"x'),
                               ('"LAYER"', "LAYER"), ('"::"', "::"),
                               (r"'\\'", "\\"), (r'"\\"', "\\"), (r"'\''", "'")):
                with self.subTest(head=head, raw=raw):
                    src = head.lower() + "\n  " + raw
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), src))
                    arg, = node.arguments
                    self.assertIsInstance(arg, ast.StringLiteral)
                    self.assertEqual((arg.value, arg.source_text), (value, raw))
                    self.assertEqual((arg.start_offset, arg.end_offset), (len(src)-len(raw), len(src)))

    def test_wrapped_heads_and_qualified_names(self):
        for head, name in zip(HEADS, ("MixEd", "Pex::Tag", "Layer:Net::Suffix"), strict=True):
            with self.subTest(head=head):
                src = " // next\r\n ".join([*head.lower().split(), name])
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, head.split())
                self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                arg, = node.arguments
                self.assertIsInstance(arg, ast.TraceName)
                self.assertEqual((arg.name, arg.source_text), (name, name))
                self.assertEqual((arg.start_offset, arg.end_offset), (src.index(name), len(src)))

    def test_distinct_requests_and_repeated_heads(self):
        heads = (*HEADS, HEADS[0])
        rows = [f'{head} "t{i}"' for i, head in enumerate(heads)]
        src = " ".join([*rows, 'PEX NETLIST "Result" HSPICE LAYOUTNAMES'])
        tree, _ = self.trees(src)
        self.check(src)
        *delimiters, request = tree.statements
        self.assertEqual(request.keywords, ["PEX", "NETLIST"])
        for i, (node, row, head) in enumerate(zip(delimiters, rows, heads, strict=True)):
            self.assertEqual((node.keywords, node.source_text), (head.split(), row))
            field, = node.arguments
            self.assertEqual(field.value, f"t{i}")

    def test_missing_and_empty(self):
        for head in HEADS:
            for tail, code, site in (("", MISSING, head), (' ""', INVALID, '""'), ("\n''", INVALID, "''")):
                with self.subTest(head=head, tail=tail):
                    src = head + tail
                    self.trees(src)
                    self.check(src, code, site)
                    self.check(src, code, site, strict=False)

    def test_boundaries_with_and_without_operand(self):
        prefix = "LAYER Metal 1\nLAYER Via 2\n"
        for following in ("Keep = COPY Metal", 'Guard::Check { COPY Via }', '"Ring" { COPY Via }',
                          "Metal AND Via", "LAYER Track 3", HEADS[2] + " Marker"):
            for gap in (" ", " // boundary\n"):
                for tail in ("", ' "one"'):
                    with self.subTest(following=following, gap=gap, tail=tail):
                        row = HEADS[1] + tail
                        src = prefix + row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src, None if tail else MISSING, row)
                        node, kept = tree.statements[2:]
                        self.assertEqual((node.source_text, kept.source_text), (row, following))
                        self.assertEqual(len(node.arguments), int(bool(tail)))

    def test_malformed_field_recovery(self):
        for head in HEADS:
            for quote in ("'", '"'):
                for prefix, raw in ((" ", quote), ("\n", quote + "!"),
                                    (" ", quote + "\\" + quote), (" X::", quote + "!")):
                    with self.subTest(head=head, prefix=prefix, raw=raw):
                        start = len(head + prefix)
                        bad = head + prefix + raw
                        error = ("validation.parse_error", "error", start, len(bad))
                        self.check_diagnostics(bad, [error], strict=True)
                        src = bad + "\nLAYER Keep 7"
                        self.check_diagnostics(src, [error], strict=True)
                        self.check_diagnostics(src, [
                            ("parser.parse_error", "warning", start, len(bad)),
                            ("semantic.error_node", "error", 0, len(bad)),
                        ], strict=False)
                        self.check_recovery(src, len(bad), len(bad) + 1)

        for tail, site in ((" 27", "27"), (" (Bad)", "("), (" Tag::", "::"), (" Tag extra", "extra"),
                           (' "one"\n"two"', '"two"'), (' "one" DELIMITER "two"', "DELIMITER"),
                           ('\n"one" [a=b]', "["), (' "one", "two"', ",")):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    bad = HEADS[0] + tail
                    src = bad + gap + "LAYER Keep 7"
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    self.check(src, "validation.parse_error", site)
                    self.check_recovery(src, len(bad), len(bad + gap))

    def check_recovery(self, src, end, following):
        roots = [parse(src, strict=False).to_dict()]
        if os.getenv("SVRF_NATIVE_EXE"):
            roots.append(json.loads(self.native(src, "--ast", "--spans")))
        for root in roots:
            error, kept = root["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, end)))
            self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (following, len(src))))
