"""Statement ownership and explicit split-gate conflicts in short controls."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.test_lvs_short_controls import CELLS, MISSING, SEEDS, SHORTS
from tests.test_lvs_short_equivalent import HEAD, PREFIX


class LvsShortStatementBoundaryTests(CrossParserChecks):
    def assert_recovery(self, row, gap, tail, site):
        src = row + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, _ = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))

    def test_incomplete_qualifier(self):
        for head in (SHORTS, SEEDS, CELLS, HEAD + " NO CELL LIST"):
            for sep in (":", "::"):
                for tail in ("Next = COPY A", "CheckA { COPY A }", "LAYER Next 2", "COPY A", "A AND B"):
                    with self.subTest(head=head, sep=sep, tail=tail):
                        self.assert_recovery(head + " SetA" + sep, "\n", tail, "SetA")

    def test_required_field_before_prefix_operation(self):
        for head, value in ((SHORTS, "ALL"), (SEEDS, "+3"), (CELLS, "SetA"),
                            (HEAD + " NO CELL LIST", "SetA"), (HEAD + " SPLIT BY", "SUBTYPE")):
            for gap in (" ", "\n"):
                with self.subTest(head=head, gap=gap):
                    row = head + gap + value
                    tree, _ = self.trees(row + " AND A B")
                    short, op = tree.statements
                    self.assertEqual((short.source_text, op.source_text), (row, "AND A B"))

    def test_missing_field_before_postfix_operation(self):
        for tail in ("Wire AREA > 1", "Wire COPY", "Wire SIZE BY 2", "Wire WITH WIDTH > 1"):
            for head in (SHORTS, SEEDS, CELLS):
                with self.subTest(head=head, tail=tail):
                    src = "LAYER Wire 1\n" + head + " " + tail
                    self.check(src, MISSING, head)
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[-1].source_text, tail)
            for body in ("", " SPLIT BY", " NO WITHIN", " NO CELL LIST"):
                with self.subTest(body=body, tail=tail):
                    self.assert_recovery(HEAD + body, " ", tail, "Wire")

    def test_option_word_as_operation_input(self):
        for body, operand in (("", "NO"), (" SPLIT BY", "SUBTYPE"), (" NO WITHIN", "TOLERANCE")):
            with self.subTest(body=body):
                self.assert_recovery(HEAD + body, "\n", operand + " AND Wire", operand)

    def test_parallel_conflict_requires_overlapping_explicit_yes(self):
        row = HEAD + " PARALLEL WITHIN TOLERANCE"
        reduce = "LVS REDUCE SPLIT GATES "
        self.check(row + "\n" + reduce + "NO")
        self.check(row + "\n" + reduce + "YES", PREFIX + "parallel", "PARALLEL")
        self.check(f"#IFDEF A\n{reduce}YES\n#ELSE\n{row}\n#ENDIF")
        self.check(f"#IFDEF A\n{reduce}YES\n#ENDIF\n{row}", PREFIX + "parallel", "PARALLEL",
                   strict=False, severity="warning")
