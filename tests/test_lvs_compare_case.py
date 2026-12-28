"""Comparison modes, ordered selectors and neighboring statements."""

from itertools import combinations

from svrf_parser import ast
from svrf_parser.command_dictionary import COMMANDS, match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks


HEAD = "LVS COMPARE CASE"
STRICT = HEAD + " STRICT"
FIELDS = ("Names", "tYPES", "SubTypes", "valUES")
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"


class LvsCompareCaseTests(CrossParserChecks):
    def test_all_ordered_subsets_and_switches(self):
        choices = [("yEs",), ("nO",)]
        for count in range(1, len(FIELDS) + 1):
            choices.extend(combinations(FIELDS, count))
        for selection in choices:
            with self.subTest(selection=selection):
                body = " // wrap\r\n  ".join(("lVs", "Compare", "caSe", *selection))
                src = "  " + body + " // end"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual(node.arguments, [s.upper() for s in selection])
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                self.assertEqual(node.source_text, body)
                for i, word in enumerate(selection):
                    self.assertIs(type(node.arguments[i]), str)
                    site = node.argument_site(i)
                    start = src.index(word)
                    self.assertEqual((site.start_offset, site.end_offset), (start, start + len(word)))
                    self.assertEqual(site.source_text, word)

    def test_conflicting_fields(self):
        self.check(HEAD, MISSING, HEAD)
        for switch in ("YES", "NO"):
            for other in ("YES", "NO", *FIELDS):
                with self.subTest(switch=switch, other=other):
                    self.check(HEAD + " " + switch + "\n" + other, SHAPE, other)
        for i, field in enumerate(FIELDS):
            for other in ("YES", "NO", *FIELDS[:i + 1]):
                with self.subTest(field=field, other=other):
                    self.check(HEAD + " " + field + " " + other, INVALID, other)
        self.check(HEAD + " NAMES TYPES\nSUBTYPES tYpEs VALUES", INVALID, "tYpEs")

    def test_exact_unquoted_fields(self):
        for bad in ('"NAMES"', '"yes"', "YeS::Mode", "Strict::Opt", "Names/LaYer", "NamesX",
                    "VAlue", "Strictly", "42", "$Mode"):
            with self.subTest(field=bad):
                src = HEAD + " " + bad + " LAYER Keep 2"
                tree, _ = self.trees(src)
                case, layer = tree.statements
                self.assertEqual(case.keywords, HEAD.split())
                self.assertEqual(case.argument_site(0).source_text, bad)
                self.assertEqual(layer.source_text, "LAYER Keep 2")
                self.check(src, INVALID, bad)
        for field, site in (("[A = COPY 1]", "["), ("(Types)", "("), ('"No', '"No')):
            self.check(HEAD + " " + field, "validation.parse_error", site)

    def test_dangling_qualifier_does_not_borrow_a_definition(self):
        src = HEAD + " Names::\nKeep = COPY 1"
        tree, _ = self.trees(src)
        first, second = tree.statements
        self.assertEqual(first.argument_site(0).source_text, "Names::")
        self.assertEqual(second.source_text, "Keep = COPY 1")
        self.check(src, INVALID, "Names::")

    def test_adjacent_statements(self):
        for gap in (" ", "\n"):
            for following in ("TYPES = COPY 1", "VALUES { COPY 1 }", "YES::Net = COPY 1",
                              "SUBTYPES AND 2", "Metal::Top OR 2", "(1 AND 2) OR 3",
                              "AND 1 2", "COPY 2", "LAYER Next 2", 'LAYOUT PATH "MiX/a.gds"',
                              "SOURCE CASE NO", STRICT + " NO"):
                with self.subTest(gap=gap, following=following):
                    body = HEAD + " Names"
                    tree, _ = self.trees(body + gap + following)
                    first, second = tree.statements
                    self.assertEqual(first.arguments, ["NAMES"])
                    self.assertEqual((first.source_text, second.source_text), (body, following))

    def test_missing_setting_leaves_definitions_intact(self):
        for following in ("YES = COPY 1", "TYPES { COPY 1 }", "STRICT = COPY 1",
                          "STRICT::Group = COPY 1", "STRICT { COPY 1 }", "LAYER Next 7"):
            with self.subTest(following=following):
                src = HEAD + " " + following
                cmd, _ = match_tokens(list(Lexer(src).tokens()), 0)
                self.assertEqual(cmd.name, HEAD)
                tree, _ = self.trees(src)
                first, second = tree.statements
                self.assertEqual((first.source_text, second.source_text), (HEAD, following))
                self.check(src, MISSING, HEAD)

    def test_strict_is_a_separate_closed_choice(self):
        self.assertEqual(COMMANDS[STRICT].route, "closed")
        for mode in ("YES", "NO"):
            src = STRICT + "\n" + mode + " " + HEAD + " tYpes"
            tree, _ = self.trees(src)
            self.check(src)
            strict, case = tree.statements
            self.assertEqual((strict.keywords, strict.arguments), ([*STRICT.split(), mode], []))
            self.assertEqual((case.keywords, case.arguments), (HEAD.split(), ["TYPES"]))
        for tail, code in (("", MISSING), (" TYPES", INVALID), (' "YES"', INVALID), (" YES NO", SHAPE)):
            self.check(STRICT + tail, code, STRICT + tail)
