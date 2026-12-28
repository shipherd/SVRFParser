"""Literal property names and adjacent operations at text directive boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


TEXT = "LAYOUT PROPERTY TEXT"
OASIS = TEXT + " OASIS"
MISSING = "semantic.directive.missing_argument"


class PropertyTextEdges(CrossParserChecks):
    def test_literal_names(self):
        quoted = [
            ('"AND"', "AND"), ("'0042'", "0042"), ('"t?+*$~"', "t?+*$~"),
            (r'"a\"b"', 'a"b'), ('"q::"', "q::"),
        ]
        qualified = [
            (r'q::"a\"b"', r'q::"a\"b"'),
            ('q::"x Y":03', 'q::"x Y":03'), ('"MiX"::a', '"MiX"::a'),
            ("COPY /* gap */ :: 'a?' : z", "COPY::'a?':z"),
            ("LAYER // wrap\r\n::a", "LAYER::a"), ("x-y::z/Tag", "x-y::z/Tag"),
        ]
        names = quoted + qualified
        row = OASIS + " " + " ".join(raw for raw, _ in names)
        src = row + " LAYER EdgeA 7"
        tree, _ = self.trees(src)
        self.check(src)
        directive, kept = tree.statements
        self.assertEqual((directive.source_text, kept.source_text), (row, "LAYER EdgeA 7"))
        start = len(OASIS) + 1
        for index, (field, (raw, value)) in enumerate(zip(directive.arguments, names, strict=True)):
            self.assertEqual((field.start_offset, field.end_offset), (start, start + len(raw)))
            self.assertEqual(field.source_text, raw)
            if index < len(quoted):
                self.assertIsInstance(field, ast.StringLiteral)
                self.assertEqual(field.value, value)
            else:
                self.assertIsInstance(field, ast.TraceName)
                self.assertEqual(field.name, value)
            start += len(raw) + 1

    def test_rule_comments_are_not_name_parts(self):
        row = OASIS + " x"
        for content in (":", "::", "("):
            with self.subTest(content=content):
                tree, _ = self.trees(row + "\n@ " + content + "\nCOPY 7")
                directive, kept = tree.statements
                self.assertEqual((directive.source_text, kept.source_text), (row, "COPY 7"))

    def test_adjacent_operations(self):
        for row in (TEXT, TEXT + " +17", OASIS, OASIS + ' p "q"'):
            for operation in ("AND 7 > 2", "INSIDE EDGE 7 8", "7 INSIDE EDGE 8",
                              "NOT INSIDE 7 8", "NOT AREA 7 > 1", "7 NOT INSIDE 8",
                              "7 AND COPY 8", "(7) NOT AND 8", "7 AREA > 1", "(7) LENGTH > 1",
                              "7 WITH WIDTH < 2", '7 NET "t"', "7 COPY", "7 SIZE BY 2", "7 AND > 1"):
                with self.subTest(row=row, operation=operation):
                    src = row + " " + operation
                    tree, _ = self.trees(src)
                    directive, kept = tree.statements
                    self.assertEqual((directive.source_text, kept.source_text), (row, operation))
                    self.check(src, MISSING if row in (TEXT, OASIS) else None, row)

    def test_qualified_operands(self):
        prefix = "LAYER q::Top 7\n"
        for row, tail in ((OASIS + " q::Top", "AND 7 8"), (OASIS + " x", "q::Top NOT INSIDE 8"),
                          (OASIS + " x", "q::Top AREA > 1"), (OASIS, "q::Top AND COPY 8"),
                          (OASIS + " x", "q\n::Top WITH WIDTH < 2"),
                          (TEXT + " 18", '"q"::Top = COPY 8')):
            with self.subTest(row=row, tail=tail):
                tree, _ = self.trees(prefix + row + " // gap\r\n" + tail)
                _, directive, kept = tree.statements
                self.assertEqual((directive.source_text, kept.source_text), (row, tail))

    def test_recovery(self):
        for row, site, gap, tail in (
            (OASIS + " p::", "::", " ", "q::Keep = COPY 7"),
            (OASIS + ' "p":', ":", " /* gap */ ", "Keep { COPY 7 }"),
            (OASIS + " p:COPY::", "::", "\n", "Keep = COPY 7"),
            (OASIS + " p:::z", "::", " ", "LAYER EdgeB 8"),
            (OASIS + ' p::"open', '"open', "\n", "COPY 8"),
            (OASIS + ' p::""', '""', " ", "LAYER EdgeB 8"),
            (OASIS + " ''::COPY", "''", "\n", "COPY 8"),
            (OASIS + " p?", "p?", " ", "AND 7 8"),
            (OASIS + " p::z?", "z?", " ", "NOT INSIDE 7 8"),
            (OASIS + " p$COPY", "$", " ", "COPY 8"),
            (OASIS + " p~z", "~", " ", "7 WITH WIDTH < 2"),
            (OASIS + " p::z*", "*", " ", "7 AREA > 1"),
            (OASIS + " p 4", "4", " ", "AND 7 8"),
            (TEXT + ' "4"', '"4"', " ", "AND 7 8"),
            (TEXT + " bad::COPY", "bad", " ", "7 AREA > 1"),
        ):
            with self.subTest(row=row, tail=tail):
                src = row + gap + tail
                start = row.index(site)
                self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, kept = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual((bad.source_text, kept.source_text), (row, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    bad, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                    self.assertEqual(offsets(kept), (len(row + gap), len(src)))
