"""Text property fields, exact heads and ownership of adjacent statements."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


TEXT = "LAYOUT PROPERTY TEXT"
OASIS = TEXT + " OASIS"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class LayoutPropertyTextTests(CrossParserChecks):
    def test_attribute_and_spans(self):
        for raw, expected in (("7", 7), ("+ // sign\n 24", 24), ("31.0", 31), (".48e2", 48)):
            for gap in (" ", " // wrap\r\n "):
                with self.subTest(raw=raw, gap=gap):
                    body = gap.join(("LaYoUt", "property", "teXt", raw))
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (TEXT.split(), body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                    attr, = node.arguments
                    self.assertIsInstance(attr, ast.NumberLiteral)
                    self.assertEqual((attr.value, attr.source_text), (expected, raw))
                    self.assertEqual((attr.start_offset, attr.end_offset), (src.index(raw), 2+len(body)))

    def test_case_sensitive_names_and_spans(self):
        for names in (["MiXeD"], ["KeyA", "keya", "KeyA", "prop", "Text::Case", "Top:3"],
                      ["Run-Id", "Dir/Cell.Name", '"Text Layer"', "'OASIS'", '"A+B"', '"017"']):
            for gap in (" ", " /* wrap */ ", " // wrap\r\n "):
                with self.subTest(names=names, gap=gap):
                    prefix = gap.join(("layout", "PrOpErTy", "TEXT", "Oasis"))
                    body = gap.join([prefix, *names])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (OASIS.split(), body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                    pos = 2 + len(prefix)
                    for field, raw in zip(node.arguments, names, strict=True):
                        pos += len(gap)
                        self.assertEqual((field.start_offset, field.end_offset), (pos, pos+len(raw)))
                        self.assertEqual(field.source_text, raw)
                        if raw[0] in "\"'":
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertEqual(field.value, raw[1:-1])
                        else:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, raw)
                        pos += len(raw)

    def test_repeated_directives(self):
        rows = [TEXT + " 12", TEXT + " 12", OASIS + " DataTag", OASIS + " DataTag dataTag"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual([n.source_text for n in tree.statements], rows)

    def test_invalid_values(self):
        for raw in ("0", "-8", "- // wrap\n 7", "+3.125", "22e-1"):
            with self.subTest(raw=raw):
                src = TEXT + " " + raw
                self.trees(src)
                self.check(src, INVALID, raw)
                self.check(src, INVALID, raw, strict=False)
        for raw in ('""', "''"):
            self.check(OASIS + " Tag " + raw + " Other", INVALID, raw)

    def test_malformed_fields(self):
        for prefix, tail, bad in (
            (TEXT, '"17"', '"17"'), (TEXT, "Attr", "Attr"), (TEXT, "+", "+"),
            (TEXT, "8um", "8um"), (TEXT, "8.5um", "5um"), (TEXT, "23\n14", "14"), (TEXT, "7 + 1", "+"),
            (TEXT, "7 extra", "extra"), (TEXT, "(7)", "("), (TEXT, "7, 8", ","),
            (OASIS, "5", "5"), (OASIS, "Tag\n8", "8"), (OASIS, "Tag, Key", ","),
            (OASIS, 'Tag "broken', '"broken'), (OASIS, "Tag (A + B)", "("),
            (OASIS, "Tag [ local = 7 ]", "["), (OASIS, "A+B", "+"), (OASIS, "Tag::", "::"),
        ):
            with self.subTest(prefix=prefix, tail=tail):
                self.check(prefix + " " + tail, SYNTAX, bad)

    def test_false_prefixes(self):
        for prefix, suffix in (("LAYOUT PROPERTY", "TEXT"), (TEXT, "OASIS")):
            for tail in (" = COPY 7", "::Next = COPY 4", " { COPY 8 }", ":Rule { COPY 3 }"):
                for gap in (" ", "\n"):
                    following = suffix + tail
                    src = prefix + gap + following
                    with self.subTest(src=src):
                        tree, _ = self.trees(src)
                        first, kept = tree.statements
                        self.assertEqual((first.keywords, first.arguments), (prefix.split(), []))
                        self.assertEqual((first.source_text, kept.source_text), (prefix, following))
            for name in (suffix + "S", '"' + suffix + '"', suffix + "::Tag"):
                found = match_tokens(list(Lexer(prefix + " " + name).tokens()), 0)
                self.assertNotEqual(found[0].name if found else None, prefix + " " + suffix)

    def test_adjacent_statements_and_missing_fields(self):
        for prefix, tail in ((TEXT, " 17"), (OASIS, " Tag"), (OASIS, ' Tag "Other"')):
            self.check(prefix, MISSING, prefix)
            for following in ("TEXT LAYER 43", "OASIS::Kept = COPY 7", "Tag { COPY 5 }",
                              "LAYER Kept 24", "COPY 7", "8 AND 9", "(1) AND 2", "AND 1 2",
                              'LAYOUT PATH "Case/Db.gds"', TEXT + " 47", OASIS + " More"):
                for gap in (" ", "\n"):
                    for body in (prefix, prefix + tail):
                        with self.subTest(body=body, gap=gap, following=following):
                            src = body + gap + following
                            tree, _ = self.trees(src)
                            first, kept = tree.statements
                            self.assertEqual((first.source_text, kept.source_text), (body, following))
                            self.assertEqual((first.end_offset, kept.start_offset), (len(body), len(body + gap)))
                            want = [(MISSING, "error", 0, len(prefix))] if body == prefix else []
                            self.check_diagnostics(src, want)

    def test_recovery_preserves_next_statement(self):
        for body, bad in ((TEXT + " 6\n12\n24", "12"), (TEXT + " wrong", "wrong"),
                          (TEXT + " -", "-"), (OASIS + " Tag 3", "3"),
                          (OASIS + " Tag [ inner = 2 ]", "["), (OASIS + " Value (A + B)", "(")):
            for following in ("Tag::Kept = COPY 1", "RuleA { COPY 3 }", "LAYER NextA 7", "1 AND 2",
                              "TEXT LAYER 16", OASIS + " Other"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, gap=gap, following=following):
                        self.assert_recovery(body, bad, gap, following)
        for tail, bad in (("Tag::", "::"), ('Tag "open', '"open'), ("Tag [ inner = 5", "[")):
            self.assert_recovery(OASIS + " " + tail, bad, "\n", "Kept = COPY 9")

    def assert_recovery(self, body, bad, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        pos = body.rindex(bad)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics],
                         [("parser.parse_error", pos, pos + len(bad))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                             [("ErrorNode", (0, len(body))), (type(kept).__name__, (len(body+gap), len(src)))])
