"""Quoted PEX comment fields and adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


COMMENT = "PEX NETLIST COMMENT"
LAYERS = "LAYER A 1\nLAYER B 2\n"


class NetlistCommentAccuracy(CrossParserChecks):
    def test_escaped_text_and_filenames(self):
        fields = (
            (r'"MiX \"FILE\" // \n\t\r\\end"', 'MiX "FILE" // \n\t\r\\end'),
            (r'"a\\\"b"', 'a\\"b'),
            (r'"dir\\"', "dir\\"),
        )
        src = COMMENT + " " + fields[0][0] + " FILE " + fields[1][0] + "\r\n" + fields[2][0]
        self.check(src)
        tree, _ = self.trees(src)
        text, files = tree.statements[0].arguments
        self.assertEqual(files.kind, "FILE")
        for arg, (raw, value) in zip([text, *files.arguments], fields, strict=True):
            self.assertIsInstance(arg, ast.StringLiteral)
            self.assertEqual((arg.source_text, arg.value), (raw, value))
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))

    def test_missing_closing_quote_recovers_at_next_statement(self):
        for prefix in ("", "FILE ", '"ok" FILE "first" '):
            for raw in ('"open', r'"escaped\"', r'"odd\\\"'):
                with self.subTest(prefix=prefix, raw=raw):
                    bad = COMMENT + " " + prefix + raw
                    src = bad + "\r\nLAYER Kept 7"
                    self.check(src, "validation.parse_error", raw)
                    self.check_diagnostics(src, [
                        ("semantic.error_node", "error", 0, len(bad)),
                        ("parser.parse_error", "warning", len(bad) - len(raw), len(bad)),
                    ], strict=False)
                    tree, _ = parse_with_diagnostics(src)
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        error, kept = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerDef", (len(bad) + 2, len(src))))

    def test_prefix_operation_does_not_take_last_string(self):
        for args in ('"note"', 'FILE "first"', '"note" FILE "first" "last"'):
            for operation in ("AND A B", "NOT INSIDE A B", "AND A >= 2", "WITH WIDTH A >= 1",
                              'NET A "B"', "COPY A"):
                with self.subTest(args=args, operation=operation):
                    row = COMMENT + " " + args
                    src = LAYERS + row + " " + operation
                    tree, _ = self.trees(src)
                    self.check(src)
                    comment, following = tree.statements[2:]
                    self.assertEqual((comment.source_text, following.source_text), (row, operation))

    def test_file_can_start_a_layer_operation(self):
        row = COMMENT + ' "note"'
        for operation in ("FILE AREA >= 1", "FILE COPY", "FILE AND 2"):
            with self.subTest(operation=operation):
                src = "LAYER FILE 1\n" + row + " " + operation
                tree, _ = self.trees(src)
                self.check(src)
                _, comment, following = tree.statements
                self.assertEqual((comment.source_text, following.source_text), (row, operation))

    def test_missing_filename_preserves_operation(self):
        bad = COMMENT + ' "note" FILE'
        for operation, site in (('(A) AND B', '('), ('"A" AREA >= 1', '"A"')):
            with self.subTest(operation=operation):
                src = LAYERS + bad + " " + operation
                self.check(src, "validation.parse_error", site)
                start = len(LAYERS + bad + " ")
                self.check_diagnostics(src, [
                    ("semantic.error_node", "error", len(LAYERS), start - 1),
                    ("parser.parse_error", "warning", start, start + len(site)),
                ], strict=False)
                tree, _ = parse_with_diagnostics(src)
                error, following = tree.statements[2:]
                self.assertEqual((error.source_text, following.source_text), (bad, operation))

    def test_file_list_stops_before_layer_expression(self):
        row = COMMENT + ' FILE "first" "last"'
        for operation in ('"A" AND B', '"A" NOT INSIDE B', '"A" AREA >= 1', '"A" NET "B"',
                          '"A" WITH WIDTH >= 1', '"A" COPY', '(A OR B) AND B', '"A" SIZE BY 2',
                          '"A" AND > 2', '$A AND 2', '1 COPY AND 2'):
            for gap in (" ", " // next\r\n"):
                with self.subTest(operation=operation, gap=gap):
                    src = LAYERS + row + gap + operation
                    tree, _ = self.trees(src)
                    self.check(src)
                    comment, following = tree.statements[2:]
                    self.assertEqual([x.value for x in comment.arguments[0].arguments], ["first", "last"])
                    self.assertEqual((comment.source_text, following.source_text), (row, operation))
