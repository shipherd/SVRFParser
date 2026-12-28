"""Incomplete DRC and ERC heads must not consume the next statement."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks, check_matrix


MISSING = "semantic.directive.missing_argument"

# No proper prefix of these heads is itself a complete command.
COMMANDS = (
    ("DRC MAXIMUM CELL NAME LENGTH", "47"),
    ("DRC MAXIMUM UNATTACHED LABEL WARNINGS", "11"),
    ("DRC MAXIMUM RESULTS", "ALL"),
    ("DRC RECON ADD CHECK", "ProbeA"),
    ("DRC RECON REMOVE CHECK", "ProbeB"),
    ("DRC AUTOMAP RESULTS DATABASE", '"route.db"'),
    ("DRC CHECK TEXT", "NONE"),
    ("DRC KEEP EMPTY", "YES"),
    ("ERC CELL NAME", "NO"),
    ("ERC CHECK TEXT", "NONE"),
    ("ERC KEEP EMPTY", "NO"),
    ("ERC MAXIMUM RESULTS", "17"),
    ("ERC PATH ALSO", "DIODE"),
    ("ERC RESULTS DATABASE", '"probe.db"'),
    ("ERC SELECT CHECK", "ProbeC"),
    ("ERC SUMMARY REPORT", '"probe.sum"'),
    ("ERC UNSELECT CHECK", "ProbeD"),
)


class DrcErcIncompleteTests(CrossParserChecks):
    def test_missing_argument_matrix(self):
        prefixes = set()
        for head, _ in COMMANDS:
            words = head.split()
            prefixes.update(" ".join(words[:n]) for n in range(1, len(words)))
        cases = []
        for prefix in sorted(prefixes):
            for head in (prefix, prefix.lower().replace(" ", "\n")):
                for tail in ("", " LAYER Keep 23", " Out = COPY 37", " Guard { COPY 37 }", " PRECISION 1000"):
                    cases.append((head + tail, [(MISSING, "error", 0, len(head))]))
        for strict in (False, True):
            with self.subTest(strict=strict):
                check_matrix(self, cases, strict=strict)

    def test_statement_boundaries(self):
        for head, following, kind in (
            ("DRC MAXIMUM CELL NAME", "LAYER Keep 23", ast.LayerDef),
            ("DRC MAXIMUM CELL", "NAME = COPY 37", ast.LayerAssignment),
            ("DRC RECON ADD", "CHECK::P = COPY 37", ast.LayerAssignment),
            ("DRC RECON REMOVE", "CHECK { COPY 37 }", ast.RuleCheckBlock),
            ("ERC CHECK", "TEXT::R { COPY 37 }", ast.RuleCheckBlock),
            ("ERC SUMMARY", "REPORT::R { COPY 37 }", ast.RuleCheckBlock),
            ("ERC MAXIMUM", "DRC CELL NAME NO", ast.Directive),
        ):
            for gap in (" ", "\n"):
                with self.subTest(head=head, following=following, gap=gap):
                    src = head + gap + following
                    self.check(src, MISSING, head)
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertIsInstance(first, ast.Directive)
                    self.assertEqual((first.keywords, first.arguments), (head.split(), []))
                    self.assertIsInstance(second, kind)
                    self.assertEqual((first.source_text, second.source_text), (head, following))

    def test_scalar_limit_reader_keeps_its_qualified_definition_error(self):
        for head, suffix in (("DRC MAXIMUM CELL NAME", "LENGTH"),
                             ("DRC MAXIMUM UNATTACHED LABEL", "WARNINGS")):
            following = suffix + "::P = COPY 37"
            for gap in (" ", "\n"):
                src = head + gap + following
                tree, ds = parse_with_diagnostics(src)
                error, assignment = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertIsInstance(assignment, ast.LayerAssignment)
                self.assertEqual((error.source_text, assignment.source_text), (head, following))
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                self.check(src, "validation.parse_error", suffix)

    def test_complete_commands(self):
        for head, value in (*COMMANDS, ("DRC MAXIMUM RESULTS DENSITY", "ALL")):
            with self.subTest(head=head):
                src = head + " " + value
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                # Closed KEEP EMPTY choices belong to the directive keywords.
                keywords = src if head.endswith(" KEEP EMPTY") else head
                self.assertEqual((node.keywords, node.source_text), (keywords.split(), src))
