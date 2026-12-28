"""Literal INCLUDE filenames and recovery, without filesystem expansion."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix


class IncludeSyntaxTests(CrossParserChecks):
    def native(self, src, *flags, rc=0):
        if "--no-includes" not in flags:
            flags = (*flags, "--no-includes")
        return super().native(src, *flags, rc=rc)

    def test_literal_filenames(self):
        valid = []
        for head in ("Include", "#include"):
            for raw, value in (
                ("${MiXeD}/t", "${MiXeD}/t"),
                ("./${Base}/${layer}/include", "./${Base}/${layer}/include"),
                ("$Dir/MiXeD-01.ext", "$Dir/MiXeD-01.ext"),
                ('"  ${Dir}/a b  "', "  ${Dir}/a b  "),
                ("'   '", "   "),
                (r'"\tX\t"', "\tX\t"),
                (r'"a\"b"', 'a"b'),
                (r"'a\\'", "a\\"),
            ):
                with self.subTest(head=head, raw=raw):
                    statement = head + " " + raw
                    src = "  " + statement + " /* tail */ // end\r\nLAYER Kept 3"
                    valid.append((src, []))
                    tree, _ = self.trees(src)
                    node, kept = tree.statements
                    self.assertIsInstance(node, ast.Include)
                    self.assertEqual((node.path, node.embedded, node.preprocessor),
                                     (value, False, head.startswith("#")))
                    self.assertEqual((node.source_text, node.start_offset, node.end_offset),
                                     (statement, 2, 2 + len(statement)))
                    self.assertEqual(kept.source_text, "LAYER Kept 3")
        check_matrix(self, valid, strict=True)

    def test_embedded_filename(self):
        for owner in ("VARIABLE Names ", "VARIABLE Names\n  ", "LAYOUT\nPATH\n  ", "DRC RESULTS\nDATABASE\n  "):
            for raw, value in (("${Dir}/part", "${Dir}/part"), ('" file "', " file ")):
                with self.subTest(owner=owner, raw=raw):
                    statement = "INCLUDE " + raw
                    src = owner + statement
                    tree, _ = self.trees(src)
                    parent, = tree.statements
                    node, = parent.values if isinstance(parent, ast.VariableDef) else parent.arguments
                    self.assertEqual((node.path, node.embedded, node.source_text), (value, True, statement))
                    self.assertEqual(parent.source_text, src)

    def test_braces_do_not_consume_rule_boundary(self):
        for head in ("INCLUDE", "#INCLUDE"):
            statement = head + " ${Dir}/part"
            tree, _ = self.trees("Guard {\n  " + statement + "}\nLAYER Kept 3")
            rule, kept = tree.statements
            node, = rule.body
            self.assertEqual((node.path, node.source_text), ("${Dir}/part", statement))
            self.assertEqual(kept.source_text, "LAYER Kept 3")

    def test_empty_paths_are_semantic_errors(self):
        for strict in (False, True):
            for head in ("INCLUDE", "#INCLUDE"):
                for tail in ("", ' ""'):
                    src = head + tail
                    self.check(src, "semantic.include.empty_path", src, strict=strict)

    def test_escaped_final_quote_at_eof(self):
        prefix = "LAYER Kept 3\r\n"
        for head in ("INCLUDE", "#INCLUDE"):
            raw = r'"odd\\\"'
            src = prefix + head + " " + raw
            self.check(src, "validation.parse_error", raw)
            self.check_diagnostics(src, [
                ("parser.parse_error", "warning", src.index(raw), len(src)),
                ("semantic.error_node", "error", len(prefix), len(src)),
            ], strict=False)

    def test_malformed_filename_ranges_and_recovery(self):
        strict, tolerant = [], []
        for head in ("INCLUDE", "#INCLUDE", "VARIABLE Names\nINCLUDE", "LAYOUT\nPATH\nINCLUDE"):
            for tail, site in (
                (' "open', '"open'),
                (" 'open", "'open"),
                (r' "open\"', r'"open\"'),
                (r" 'open\'", r"'open\'"),
                (" one two", "two"),
                (' "one" "two"', '"two"'),
                (' "one"suffix', "suffix"),
                (" ${}/part", "{"),
                (" ${Open", "{"),
            ):
                with self.subTest(head=head, tail=tail):
                    bad = head + tail
                    src = "  " + bad + "\r\nLAYER Kept 3"
                    pos = src.index(site)
                    strict.append((src, [("validation.parse_error", "error", pos, pos + len(site))]))
                    tolerant.append((src, [
                        ("parser.parse_error", "warning", pos, pos + len(site)),
                        ("semantic.error_node", "error", 2, 2 + len(bad)),
                    ]))
                    tree, warnings = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, "LAYER Kept 3"))
                    warning, = warnings
                    self.assertEqual(warning.snippet, site)
                    line = head.count("\n") + 1
                    col = pos - src.rfind("\n", 0, pos)
                    self.assertEqual((warning.line, warning.col, warning.end_line, warning.end_col),
                                     (line, col, line, col + len(site)))
        check_matrix(self, strict, strict=True)
        check_matrix(self, tolerant)
