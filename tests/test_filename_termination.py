"""Quote closure and recovery for dictionary filename operands."""

import unittest

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.command_dictionary import FILENAME_DIRECTIVES
from svrf_parser.exceptions import ParseError
from tests.parser_checks import check_matrix


class FilenameTermination(unittest.TestCase):
    def test_unterminated_filenames(self):
        strict, recovering = [], []
        following = ("A = COPY 1", "B { COPY A }")
        for head in sorted(FILENAME_DIRECTIVES):
            for quote, other in (('"', "'"), ("'", '"')):
                for gap, value in ((" ", quote), (" ", quote + "x"), ("\n", quote + "x" + other),
                                   ("\r\n", quote + "x\\" + quote), (" x ", quote + "y"),
                                   (" ", quote + "x\\"), (" ", quote + "xy" + "\\" * 3)):
                    with self.subTest(head=head, gap=gap, value=value):
                        broken = head + gap + value
                        src = "\n".join((broken, *following))
                        start, end = len(head + gap), len(broken)
                        with self.assertRaises(ParseError):
                            parse(src, strict=True)
                        tree, warnings = parse_with_diagnostics(src)
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in warnings],
                                         [("parser.parse_error", start, end)])
                        bad, assignment, rule = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertEqual(bad.source_text, broken)
                        self.assertEqual((assignment.source_text, rule.source_text), following)
                        strict.append((src, [("validation.parse_error", "error", start, end)]))
                        recovering.append((src, [("parser.parse_error", "warning", start, end),
                                                 ("semantic.error_node", "error", 0, end)]))
                src = head + " " + quote + "x\\"
                strict.append((src, [("validation.parse_error", "error", len(head) + 1, len(src))]))
        check_matrix(self, strict, strict=True)
        check_matrix(self, recovering)

    def test_closed_filenames(self):
        cases = []
        for head in sorted(FILENAME_DIRECTIVES):
            for quote in ('"', "'"):
                for body, expected in (("x\\" + quote + "y", "x" + quote + "y"), ("x\\\\", "x\\"),
                                       ("x\\\ny", "x\ny"), ("x\\\r\ny", "x\ny")):
                    value = quote + body + quote
                    src = head + " " + value
                    node, = parse(src, strict=True).statements
                    self.assertEqual(node.arguments, [expected])
                    self.assertEqual(node.argument_site(0).source_text, value)
                    cases.append((src, []))
        check_matrix(self, cases, strict=True)
