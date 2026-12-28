"""Incomplete input commands must leave the next statement intact."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix


MISSING = "semantic.directive.missing_argument"
PREFIXES = (
    "LAYOUT", "SOURCE", "LAYOUT ALLOW DUPLICATE", "LAYOUT CELL",
    "LAYOUT CLONE ROTATED", "LAYOUT CLONE TRANSFORMED", "LAYOUT CONVERT",
    "LAYOUT CONVERT MULTIGON", "LAYOUT ERROR ON", "LAYOUT INPUT EXCEPTION",
    "LAYOUT MERGE ON", "LAYOUT NET", "LAYOUT PLACE", "LAYOUT PLACEMENT",
    "LAYOUT PROCESS BOX", "LAYOUT PROCESS NODE", "LAYOUT PROPERTY",
    "LAYOUT RENAME", "LAYOUT USE DATABASE",
)
# A following LAYER could complete these commands instead of starting a declaration.
LAYER_PREFIXES = (
    "LAYOUT BASE", "LAYOUT CLONE BY", "LAYOUT DUMMY", "LAYOUT FILL", "LAYOUT GRATING",
    "LAYOUT IGNORE", "LAYOUT MULTIGON", "LAYOUT PHOTONICS", "LAYOUT TOP",
)


class InputIncompleteTests(CrossParserChecks):
    def test_missing_final_word(self):
        cases = []
        for head in PREFIXES + LAYER_PREFIXES:
            want = [(MISSING, "error", 0, len(head))]
            cases.append((head, want))
            for gap in (" ", "\n"):
                if head not in LAYER_PREFIXES:
                    cases.append((head + gap + "LAYER Kept 37", want))
                for following in ("Kept = COPY 37", "Kept { COPY 37 }"):
                    cases.append((head + gap + following, want))
        for strict in (False, True):
            with self.subTest(strict=strict):
                check_matrix(self, cases, strict=strict)

    def test_statement_boundaries(self):
        for head, gap, following, kind in (
            ("LAYOUT INPUT EXCEPTION", " ", "LAYER Kept 37", ast.LayerDef),
            ("layout\nInput Exception", "\n", "RDB = COPY 37", ast.LayerAssignment),
            ("LAYOUT CLONE BY", " ", "POLYGON { COPY 37 }", ast.RuleCheckBlock),
            ("SOURCE", "\n", "PATH = COPY 37", ast.LayerAssignment),
        ):
            src = head + gap + following
            for strict in (False, True):
                with self.subTest(src=src, strict=strict):
                    self.check(src, MISSING, head, strict=strict)
                    self.check("  " + src, MISSING, head, strict=strict)
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                prefix, kept = tree.statements
                self.assertIsInstance(prefix, ast.Directive)
                self.assertIsInstance(kept, kind)
                self.assertEqual((prefix.source_text, kept.source_text), (head, following))

    def test_complete_commands(self):
        cases = [
            ('LAYOUT INPUT EXCEPTION RDB "rdb37"', []),
            ("LAYOUT CLONE BY POLYGON 0 0 7 5 37", []),
            ("LAYOUT CLONE BY LAYER 37", []),
            ('SOURCE\nPATH "net37"', []),
            ("SOURCE PRIMARY", []),
        ]
        for strict in (False, True):
            with self.subTest(strict=strict):
                check_matrix(self, cases, strict=strict)
