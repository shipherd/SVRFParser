"""Boundary and validation checks for LVS report flags and name patterns."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


REPORT = "LVS REPORT OPTION"
NAMES = "LVS NON USER NAME"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class ReportOptionEdges(CrossParserChecks):
    def test_repetitions_preserve_order(self):
        rows = [
            REPORT + " av A AV a",
            REPORT + " none",
            REPORT + " NONE",
            NAMES + ' PORT "x7" x7 "x7"',
            NAMES + " PORT x7",
        ]
        src = " ".join(rows)
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([s.source_text for s in tree.statements], rows)
        self.assertEqual([f.kind for f in tree.statements[0].arguments], ["AV", "A", "AV", "A"])
        self.assertEqual([f.source_text for f in tree.statements[3].arguments[1:]], ['"x7"', 'x7', '"x7"'])

    def test_invalid_flags(self):
        for tail, site in (("av nOne AV", "nOne"), ("NONE none", "none"), ("NONE BadFlag", "BadFlag"),
                           ("A E10", "E10"), ("A YES", "YES"), ('A "A"', '"A"')):
            with self.subTest(tail=tail):
                src = REPORT + " " + tail + " LVS REPORT MAXIMUM 8"
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].source_text, REPORT + " " + tail)

    def test_operations_after_fields(self):
        for row in (REPORT + " AV", REPORT + " NONE", NAMES + ' NET "x8"', NAMES + " PORT X8"):
            for following in ("AND 1 2", "1 AND 2", "(1) AND 2", "(1) NOT INSIDE 2", "COPY 1", "1 AND COPY 2",
                              "NOT INSIDE 1 2", "1 NOT INSIDE 2", "1 AREA > 2", "1 WITH WIDTH > 2",
                              '1 NET "z8"', "PORT DEPTH ALL", "AV = COPY 3", "LVS REPORT OPTION A"):
                for gap in (" ", " // next\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        self.assertEqual([s.source_text for s in tree.statements], [row, following])

    def test_pattern_symbols(self):
        self.check(NAMES + ' NET "x?" "z?j" "u*"')
        for pattern, site in (("x?", "x?"), ("z?j", "z?"), ("u*", "*")):
            with self.subTest(pattern=pattern):
                self.check(NAMES + " NET " + pattern + " LAYER Kept 7", SYNTAX, site)

    def test_following_statement_is_not_a_selector(self):
        for following in ("PORT DEPTH ALL", "NET = COPY 2", "INSTANCE { COPY 1 }"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    src = NAMES + gap + following
                    self.check(src, SYNTAX, following.split()[0])
                    tree, _ = parse_with_diagnostics(src)
                    self.assertEqual([s.source_text for s in tree.statements], [NAMES, following])

    def test_recovery(self):
        for bad, site in ((REPORT + " A 5 junk", "5"), (REPORT + " A 5", "5"), (REPORT + " A [ local = 4 ]", "["),
                          (NAMES + " PORT x (COPY 2)", "("), (NAMES + " NET x[inner = 7]", "[")):
            for following in ("LAYER Kept 7", "(1) AND 2", "AND 1 2", "LVS REPORT OPTION NONE"):
                with self.subTest(bad=bad, following=following):
                    src = bad + " " + following
                    pos = bad.index(site)
                    self.check_diagnostics(src, [(SYNTAX, "error", pos, pos + len(site))])
                    tree, warnings = parse_with_diagnostics(src)
                    self.assertEqual([w.code for w in warnings], ["parser.parse_error"])
                    self.assertIsInstance(tree.statements[0], ast.ErrorNode)
                    self.assertEqual([s.source_text for s in tree.statements], [bad, following])
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        error, kept = native["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual(offsets(kept), (len(bad) + 1, len(src)))

    def test_selector_variable(self):
        for declaration in ('"nEt"', '"PORT"', '"INSTANCE"', "ENVIRONMENT"):
            with self.subTest(declaration=declaration):
                src = "VARIABLE TargetKey " + declaration + "\n" + NAMES + ' targetKey "n8"'
                self.check(src)
                tree, _ = self.trees(src)
                selector, _ = tree.statements[1].arguments
                self.assertIsInstance(selector, ast.TraceName)
                self.assertEqual(selector.name, "targetKey")
        src = 'VARIABLE ModeKey "NET" ' + REPORT + ' AV\n' + NAMES + ' "modeKey" p8'
        self.check(src)
        tree, _ = self.trees(src)
        self.assertIsInstance(tree.statements[-1].arguments[0], ast.StringLiteral)

    def test_unknown_or_invalid_selector_variable(self):
        use = NAMES + ' targetKey "n8"'
        for value in ("4", '"OTHER"', '""', '"PORT" "NET"'):
            with self.subTest(value=value):
                self.check("VARIABLE TargetKey " + value + "\n" + use, SYNTAX, "targetKey")
        definition = 'VARIABLE TargetKey "NET"'
        self.check(use + "\n" + definition, SYNTAX, "targetKey")
        self.check("#DEFINE Mark " + definition + "\n" + use, SYNTAX, "targetKey")
        self.check("DMACRO Local { " + definition + " }\n" + use, SYNTAX, "targetKey")
        self.check("#IFDEF Pick\n" + definition + "\n#ELSE\n" + use + "\n#ENDIF", SYNTAX, "targetKey")
        self.check("#IFDEF Pick\n" + definition + "\n" + use + "\n#ENDIF")
