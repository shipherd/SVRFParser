"""A partial SPICE head must not claim the next definition or directive."""

from svrf_parser import ast
from svrf_parser.command_dictionary import COMMANDS
from tests.parser_checks import CrossParserChecks, check_matrix


class SpiceGuardedNames(CrossParserChecks):
    def assert_split(self, head, gap, tail, expected, setup=""):
        src = setup + head + gap + tail
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements), 2 + bool(setup))
        partial, kept = tree.statements[-2:]
        self.assertEqual(partial.to_dict(False), ast.Directive(head.split()).to_dict(False))
        self.assertEqual(kept.to_dict(False), expected.to_dict(False))
        end = len(setup + head)
        self.assertEqual((partial.source_text, partial.start_offset, partial.end_offset),
                         (head, len(setup), end))
        self.assertEqual((kept.source_text, kept.start_offset, kept.end_offset),
                         (tail, end + len(gap), len(src)))
        self.check(src, "semantic.directive.missing_argument", head)

    def test_wrapped_qualifier_before_definition(self):
        for head, tail, expected in (
            ("LVS SPICE", "OPTION\n::Q = COPY 1",
             ast.LayerAssignment("OPTION::Q", ast.UnaryOp("COPY", ast.NumberLiteral(1)))),
            ("LVS SPICE ALLOW FLOATING", "PINS // wrap\r\n:Q { COPY 2 }",
             ast.RuleCheckBlock("PINS:Q", body=[ast.UnaryOp("COPY", ast.NumberLiteral(2))])),
        ):
            with self.subTest(head=head):
                self.assert_split(head, " ", tail, expected)

    def test_command_suffix_definition_matrix(self):
        cases = []
        for name in sorted(COMMANDS):
            if not name.startswith("LVS SPICE "):
                continue
            head, word = name.rsplit(" ", 1)
            for gap in (" ", "\n"):
                for namespace in ("", "::A", "\n::A"):
                    for suffix in (" = COPY 9", " { COPY 3 }"):
                        tail = word + namespace + suffix
                        src = head + gap + tail
                        cases.append((src, [("semantic.directive.missing_argument", "error", 0, len(head))]))
        check_matrix(self, cases, strict=True)

    def test_following_directive_owns_its_first_word(self):
        for gap in (" ", "\n"):
            for command in ("PORT DEPTH", "PORT LAYER TEXT", "PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON"):
                with self.subTest(command=command, gap=gap):
                    expected = ast.Directive(command.split(), [ast.NumberLiteral(1)])
                    self.assert_split("LVS SPICE", gap, command + " 1", expected)
            for command in ("EXCLUDE ACUTE", "EXCLUDE ANGLED", "EXCLUDE OFFGRID", "EXCLUDE SKEW"):
                with self.subTest(command=command, gap=gap):
                    expected = ast.Directive(command.split(), [ast.LayerRef("ZQ")])
                    self.assert_split("LVS SPICE", gap, command + " ZQ", expected, "LAYER ZQ 9\n")

    def test_complete_head_takes_precedence(self):
        for command, value in (("PORT ANNOTATIONS", "YES"), ("EXCLUDE CELL", "ZQ")):
            with self.subTest(command=command):
                src = "LVS SPICE\n" + command + " " + value
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, ["LVS", "SPICE", *command.split()])
                self.assertEqual((node.source_text, node.start_offset, node.end_offset), (src, 0, len(src)))
                self.check(src)
