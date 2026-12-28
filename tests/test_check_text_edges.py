"""CHECK TEXT fields and the operations immediately adjacent to them."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix
from tests.reference_tree import offsets


DRC, ERC = "DRC CHECK TEXT", "ERC CHECK TEXT"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class CheckTextEdges(CrossParserChecks):
    def test_field_before_prefix(self):
        for row in (DRC + ' "ALL"', DRC + " nOne/Out", ERC + " ALL RFI",
                    ERC + " COMMENTS 'NONE'", ERC + " NONE Dest", DRC + " LAYER::D"):
            for operation in ("AND 7 8", "NOT INSIDE 7 8", "AND 7 > 1", "COPY 7",
                              "NOT AREA 7 > 1", "NOT WITH WIDTH 7 > 1"):
                with self.subTest(row=row, operation=operation):
                    src = row + " " + operation
                    tree, _ = self.trees(src)
                    directive, kept = tree.statements
                    self.assertEqual((directive.source_text, kept.source_text), (row, operation))
                    last = directive.arguments[-1]
                    field = row.split()[-1]
                    self.assertEqual((last.source_text, last.start_offset, last.end_offset),
                                     (field, len(row)-len(field), len(row)))
                    if field.startswith(("'", '"')):
                        self.assertIsInstance(last, ast.StringLiteral)
                        self.assertEqual(last.value, field[1:-1])
                    self.check(src)

    def test_operation_owns_left_operand(self):
        declarations = "LAYER RFI 7\n"
        for head in (DRC, ERC):
            for suffix, gap in (("", " "), (" ALL", " // next\r\n"), (' NONE "RFI"', " ")):
                for operation in ("RFI AND 8", "RFI AND COPY 8", '"RFI" NOT INSIDE 8',
                                  "7 AREA > 1", "7 WITH WIDTH < 2", '7 NET "Pin"',
                                  "7 SIZE BY 2", "7 COPY", "7 AND > 1", "7 NOT AREA > 1",
                                  "7 NOT WITH WIDTH < 2", "7 NET INTERACT 8 > 1"):
                    with self.subTest(head=head, suffix=suffix, operation=operation):
                        row = head + suffix
                        src = declarations + row + gap + operation
                        tree, _ = self.trees(src)
                        _, directive, kept = tree.statements
                        self.assertEqual((directive.source_text, kept.source_text), (row, operation))
                        self.check(src, None if suffix else MISSING, head)

    def test_filename_diagnostics(self):
        cases = []
        for row in (DRC, ERC + " NONE"):
            for field in ('""', "''", "$", "${}", '"A/$/B"', "'${}/B'", '"A/${B"'):
                prefix = row + " /* file */ "
                src = prefix + field + " AND 7 8"
                cases.append((src, [(INVALID, "error", len(prefix), len(prefix+field))]))
            for field in ("A$B", '"A/${B}/C"', "ALL/Db", '"RFI"'):
                cases.append((row + " " + field, []))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_operation_word_in_path(self):
        for field in ("COPY/Db", "AND-Db", "NOT+Db", "LAYER::Db", "NET/Db"):
            with self.subTest(field=field):
                row = ERC + " ALL RFI " + field
                src = row + " COPY 7"
                tree, _ = self.trees(src)
                directive, kept = tree.statements
                self.assertEqual((directive.source_text, kept.source_text), (row, "COPY 7"))
                self.assertEqual(directive.arguments[-1].name, field)
                self.check(src)

    def test_missing_before_definition(self):
        for head in (DRC, ERC):
            for following in ('"RFI" = COPY 7', 'RFI::"K" = COPY 7', "ALL::K { COPY 7 }", "NONE = COPY 7"):
                with self.subTest(head=head, following=following):
                    rows = [head, following, head + " COMMENTS"]
                    src = " ".join(rows)
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], rows)
                    self.check_diagnostics(src, [(MISSING, "error", 0, len(head))])

    def test_recovery(self):
        for row, site, gap, following in (
            (DRC + " NONE RFI", "RFI", " ", "AND 7 8"),
            (ERC + ' "ALL"', '"ALL"', " ", "NOT INSIDE 7 8"),
            (ERC + ' NONE D "RFI"', '"RFI"', " ", "AND 7 8"),
            (DRC + " ALL (X = COPY 7)", "(", " ", "LAYER K 9"),
            (ERC + " RFI D (COPY 7)", "(", " ", "7 AREA > 1"),
            (DRC + " NONE (COPY 7)", "(", " ", "COPY 8"),
            (DRC + " ALL D::", "::", "\n", "RFI = COPY 7"),
            (ERC + " ALL RFI:", ":", " ", "K { COPY 7 }"),
            (DRC + ' "open', '"open', "\n", "7 WITH WIDTH < 2"),
        ):
            with self.subTest(row=row, following=following):
                src = row + gap + following
                pos = row.rindex(site)
                self.check_diagnostics(src, [(SYNTAX, "error", pos, pos+len(site))])
                tree, diagnostics = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                bad, kept = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual((bad.source_text, kept.source_text), (row, following))
                if os.getenv("SVRF_NATIVE_EXE"):
                    bad, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                    self.assertEqual(offsets(kept), (len(row+gap), len(src)))
