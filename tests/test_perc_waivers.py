"""Typed waiver directives, guarded settings and statement ownership."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PATH = "PERC WAIVER PATH"
COMMENT = "PERC WAIVER COMMENT"
DUPLICATE = "semantic.perc_waivers.duplicate_path"


class PercWaiversTests(CrossParserChecks):
    def test_wrapped_path_and_abort_phrase(self):
        name = "${RunDir}/Mixed/db-42.waiv"
        phrase = "aBoRt\nunwaivable"
        src = "perc\nwaiver\npath\n" + name + "\n" + phrase
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (PATH.split(), src))
        path, abort = node.arguments
        self.assertIsInstance(path, ast.TraceName)
        self.assertEqual((path.name, path.source_text), (name, name))
        self.assertIsInstance(abort, ast.GeometryOption)
        self.assertEqual((abort.kind, abort.arguments), ("ABORT UNWAIVABLE", []))
        self.assertEqual((abort.start_offset, abort.end_offset), (src.index(phrase), len(src)))
        self.assertEqual(abort.source_text, phrase)

    def test_filenames_not_options_or_layer_expressions(self):
        for name in ("$DB/Result.dat", "./Dir/Case+7", "ABORT::File", "unwaivable/file",
                     "Layer:File", '"Some File.waiv"', '"ABORT"'):
            with self.subTest(name=name):
                src = PATH + " " + name
                tree, _ = self.trees(src)
                self.check(src)
                field, = tree.statements[0].arguments
                if name.startswith('"'):
                    self.assertIsInstance(field, ast.StringLiteral)
                    self.assertEqual(field.value, name[1:-1])
                else:
                    self.assertIsInstance(field, ast.TraceName)
                    self.assertEqual(field.name, name)
                self.assertEqual((field.start_offset, field.end_offset), (len(PATH) + 1, len(src)))

    def test_comments_repeat_and_keep_literal_text(self):
        first = r'"Ticket \"A\" for ^tag^Rev"'
        second = r'"\\^literal ^tag\\end ^ "'
        src = ('VARIABLE tag "Green" "Blue"\nVARIABLE Rev 5\n'
               + COMMENT + "\n" + first + " " + COMMENT + " " + second)
        tree, _ = self.trees(src)
        self.check(src)
        for node, raw, value in zip(tree.statements[2:], (first, second),
                                    ('Ticket "A" for ^tag^Rev', r"\^literal ^tag\end ^ "), strict=True):
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, COMMENT.split())
            field, = node.arguments
            self.assertIsInstance(field, ast.StringLiteral)
            self.assertEqual((field.value, field.source_text), (value, raw))
            self.assertEqual((field.start_offset, field.end_offset), (src.index(raw), src.index(raw) + len(raw)))

    def test_semantic_sites(self):
        for src, code, site in ((PATH + ' ""', "semantic.directive.invalid_value", '""'),
                                (COMMENT + ' ""', "semantic.directive.invalid_value", '""'),
                                (COMMENT + ' "check ^absent"', "semantic.varref.undefined", '"check ^absent"')):
            with self.subTest(code=code):
                self.trees(src)
                self.check(src, code, site, strict=False)

    def test_variable_order_and_value_shape(self):
        site = '"^setting"'
        use = COMMENT + " " + site
        self.check(use + "\nVARIABLE setting 4", "semantic.variable.before_definition", site)
        for values in ("", " 1 2", ' "left" 9', " 3 + 4", ' "X" "Y"', " ENVIRONMENT"):
            with self.subTest(values=values):
                src = "VARIABLE setting" + values + "\n" + use
                self.trees(src)
                if values in ("", " 1 2", ' "left" 9'):
                    self.check(src, "semantic.directive.invalid_value", site)
                else:
                    self.check(src)

    def test_path_is_unique_per_configuration(self):
        first, second = PATH + " One.db", PATH + " Two.db ABORT UNWAIVABLE"
        branches = "#IFDEF W\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
        self.trees(branches)
        self.check(branches)
        for prefix in (first, branches):
            src = prefix + "\n" + second
            self.trees(src)
            self.check(src, DUPLICATE, second, strict=False)
        self.check("#IFDEF W\n" + first + "\n#ENDIF\n" + second, DUPLICATE, second,
                   strict=False, severity="warning")

    def test_adjacent_definitions_and_operations(self):
        for statement in (PATH + " Test.db", PATH + " Test.db ABORT UNWAIVABLE", COMMENT + ' "ok"'):
            for following in ("ABORT = COPY M1", "ABORT::Keep = COPY M1", "UNWAIVABLE { COPY M1 }",
                              "M1 AND M2", "LAYER Keep 7"):
                for gap in (" ", "\n"):
                    with self.subTest(statement=statement, following=following, gap=gap):
                        tree, _ = self.trees(statement + gap + following)
                        waiver, kept = tree.statements
                        self.assertEqual((waiver.source_text, kept.source_text), (statement, following))

    def test_missing_wrong_repeated_and_extra_fields(self):
        for src, site in (
            (PATH, ""), (COMMENT, ""), (PATH + " ABORT UNWAIVABLE", "ABORT"),
            (PATH + " Test.db ABORT", ""), (PATH + " Test.db UNWAIVABLE", "UNWAIVABLE"),
            (PATH + ' Test.db ABORT "UNWAIVABLE"', '"UNWAIVABLE"'),
            (PATH + " Test.db ABORT UNWAIVABLE\nABORT UNWAIVABLE", "ABORT"),
            (PATH + " Test.db ABORT UNWAIVABLE extra", "extra"), (PATH + ' Test.db "other"', '"other"'),
            (COMMENT + " bare", "bare"), (COMMENT + " 17", "17"), (COMMENT + ' "one"\n"two"', '"two"'),
            (COMMENT + ' "note" ABORT UNWAIVABLE', "ABORT"),
        ):
            with self.subTest(src=src):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                self.check(src, "validation.parse_error", site)

    def test_recovery_keeps_the_next_statement(self):
        for bad, following, site in (
            (PATH, "Keep = COPY M1", "Keep"), (COMMENT, '"Named" { COPY M1 }', '"Named"'),
            (PATH + " Test.db\nABORT", "UNWAIVABLE::Keep = COPY M1", "UNWAIVABLE"),
            (PATH + " Test.db ABORT", "UNWAIVABLE { COPY M1 }", "UNWAIVABLE"),
            (COMMENT + " bare", "LAYER Keep 7", "bare"),
            (PATH + " Test.db LAYER::COPY", "Keep = COPY M1", "LAYER"),
            (PATH + " Test.db ABORT UNWAIVABLE ABORT UNWAIVABLE", "Keep { COPY M1 }", "ABORT"),
            (PATH + " Test.db ABORT UNWAIVABLE\nABORT\nUNWAIVABLE", "RuleA { COPY M1 }", "ABORT"),
            (COMMENT + ' "one" "two"', PATH + " Test.db", '"two"'),
        ):
            for gap in (" ", "\n"):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + following
                    self.check(src, "validation.parse_error", site)
                    tree, diagnostics = parse_with_diagnostics(src)
                    issue, = diagnostics
                    pos = src.rindex(site)
                    self.assertEqual((issue.code, issue.start_offset, issue.end_offset),
                                     ("parser.parse_error", pos, pos + len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, next_node = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((next_node["type"], offsets(next_node)),
                                         (type(kept).__name__, (len(bad + gap), len(src))))
