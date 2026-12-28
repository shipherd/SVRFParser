"""Literal and recovery boundaries for layout net lists."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class LayoutNetListFieldBoundaries(CrossParserChecks):
    def test_numeric_text_and_wildcards(self):
        src = 'LAYOUT NET LIST Bus2 "007" 7Tap 12? !34? "!45" "a+b"'
        tree, _ = self.trees(src)
        row, = tree.statements
        self.assertEqual([arg.source_text for arg in row.arguments],
                         ['Bus2', '"007"', '7Tap', '12?', '!34?', '"!45"', '"a+b"'])
        self.assertIsInstance(row.arguments[1], ast.StringLiteral)
        self.check(src)
        self.check('LAYOUT NET LIST "007" pin', "semantic.net_list.name", '"007"')

    def test_regex_delimiters(self):
        src = r'LAYOUT NET LIST Bus2 "/a\\/tail" "!/b[/]c/me"'
        self.trees(src)
        self.check(src)
        bad = '"!/b[/]c/ix"'
        self.check(src + " " + bad, "semantic.net_list.regex_flags", bad)

    def test_malformed_fields_keep_following_directive(self):
        following = "LAYOUT NET LIST NextSet tap"
        for fields, site in (
            ("007 pin", "007"), ("Bus2 007", "007"), ("Bus2 pin 1.5e2", "1.5e2"),
            ("Bus2 pin !42", "!"), ("Bus2 pin+tap", "pin"), ("Bus2 1-2", "1"),
            ("Bus2 /LAYER/i", "/"), ("Bus2 pin !/COPY/", "!"),
            ("Bus2 pin (local = COPY base)", "("), ("Bus2 pin [local = COPY base]", "["),
            ("Bus2 pin ((bad", "("), ("Bus2 pin~tap", "pin"), ("Bus2 pin$tap", "pin"),
            ("Bus2 pin::tap", "pin"),
        ):
            for gap in (" ", "\r\n"):
                with self.subTest(fields=fields, gap=gap):
                    bad = "LAYOUT NET LIST " + fields
                    src = bad + gap + following
                    start = bad.index(site)
                    self.check_diagnostics(src, [
                        ("validation.parse_error", "error", start, start + len(site))])
                    tree, _ = parse_with_diagnostics(src)
                    failed, kept = tree.statements
                    self.assertIsInstance(failed, ast.ErrorNode)
                    self.assertEqual((failed.source_text, kept.source_text), (bad, following))
